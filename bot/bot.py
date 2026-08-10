from __future__ import annotations

import math
import logging
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeAlias

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from main import Product, ProductCatalog, get_product, load_recipes, solve_ticket_maximizer


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

ProductRates: TypeAlias = dict[Product, float]
CommandBuilder: TypeAlias = Callable[[], tuple[Product, float]]
DISCORD_MESSAGE_LIMIT = 2000
CODE_BLOCK_OVERHEAD = len("```\n") + len("\n```")


def parse_product_rates(value: str, catalog: Mapping[str, Product]) -> ProductRates:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("請輸入至少一項產品，格式為 Product*rate")

    parsed: ProductRates = {}
    for raw_item in value.split("+"):
        item = raw_item.strip()
        if not item:
            raise ValueError("產品項目不可為空，格式為 Product*rate+Product*rate")
        if item.count("*") != 1:
            raise ValueError(f"產品項目格式錯誤: {item}")

        product_text, rate_text = (part.strip() for part in item.split("*", 1))
        if not product_text or not rate_text:
            raise ValueError(f"產品項目格式錯誤: {item}")

        try:
            rate = float(rate_text)
        except ValueError as error:
            raise ValueError(f"產率必須是數字: {rate_text}") from error
        if not math.isfinite(rate):
            raise ValueError(f"產率必須是有限數字: {rate_text}")
        if rate < 0:
            raise ValueError(f"產率不可為負數: {rate_text}")

        product = get_product(product_text, catalog)
        parsed[product] = parsed.get(product, 0.0) + rate

    return parsed


def product_command_data(value: str, catalog: Mapping[str, Product]) -> tuple[Product, float]:
    if "+" in value:
        raise ValueError("單一產品查詢只能輸入一項產品")

    rates = parse_product_rates(value, catalog)
    product, rate = next(iter(rates.items()))
    if rate <= 0:
        raise ValueError("單一產品的產率必須大於 0")
    return product, rate


def combination_command_data(value: str, catalog: Mapping[str, Product]) -> tuple[Product, float]:
    rates = parse_product_rates(value, catalog)
    if not any(rate > 0 for rate in rates.values()):
        raise ValueError("組合至少需要一項大於 0 的產率")
    combination = Product("配方組合", rate=1.0, recipe=rates, machine_name="組合")
    return combination, 1.0


def solve_command_data(
    targets_text: str,
    resources_text: str,
    catalog: Mapping[str, Product],
) -> tuple[Product, float]:
    targets = parse_product_rates(targets_text, catalog)
    supplied_resources = parse_product_rates(resources_text, catalog)
    solution = solve_ticket_maximizer(targets, supplied_resources, catalog)
    return solution, 1.0


def ids_command_data(catalog: Mapping[str, Product]) -> str:
    products = sorted(catalog.values(), key=lambda product: (product.name, product.id))
    return "\n".join(f"{product.name}: {product.id}" for product in products)


def split_text(text: str, limit: int = DISCORD_MESSAGE_LIMIT) -> list[str]:
    if limit <= 0:
        raise ValueError("訊息限制必須大於 0")
    if not text:
        return [""]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_length = 0

    def flush() -> None:
        nonlocal current_lines, current_length
        if current_lines:
            chunks.append("\n".join(current_lines))
            current_lines = []
            current_length = 0

    for line in text.splitlines():
        if len(line) > limit:
            flush()
            chunks.extend(line[index : index + limit] for index in range(0, len(line), limit))
            continue

        line_length = len(line) if not current_lines else len(line) + 1
        if current_lines and current_length + line_length > limit:
            flush()
        current_lines.append(line)
        current_length += len(line) if len(current_lines) == 1 else len(line) + 1

    flush()
    return chunks or [""]


class _TreeNode:
    def __init__(self, line: str, prefix: str, is_last: bool) -> None:
        self.line = line
        self.prefix = prefix
        self.is_last = is_last
        self.children: list[_TreeNode] = []


def _tree_connector_index(line: str) -> int | None:
    positions = [
        position
        for connector in ("├ ", "└ ")
        if (position := line.find(connector)) >= 0
    ]
    return min(positions) if positions else None


def _parse_tree(tree_text: str) -> _TreeNode | None:
    lines = tree_text.splitlines()
    if not lines:
        return None

    root = _TreeNode(lines[0], "", True)
    stack: list[tuple[_TreeNode, str]] = [(root, "    ")]

    for line in lines[1:]:
        connector_index = _tree_connector_index(line)
        if connector_index is None:
            return None

        prefix = line[:connector_index]
        while stack and prefix != stack[-1][1]:
            stack.pop()
        if not stack:
            return None

        is_last = line.startswith("└ ", connector_index)
        node = _TreeNode(line, prefix, is_last)
        stack[-1][0].children.append(node)
        child_prefix = prefix + ("    " if is_last else "│ ")
        stack.append((node, child_prefix))

    return root


def _render_tree_node(node: _TreeNode) -> str:
    lines = [node.line]
    for child in node.children:
        lines.append(_render_tree_node(child))
    return "\n".join(lines)


def _pack_tree_parts(parts: list[str], limit: int) -> list[str]:
    chunks: list[str] = []
    current_parts: list[str] = []
    current_length = 0

    for part in parts:
        part_length = len(part) if not current_parts else len(part) + 1
        if current_parts and current_length + part_length > limit:
            chunks.append("\n".join(current_parts))
            current_parts = []
            current_length = 0
            part_length = len(part)

        current_parts.append(part)
        current_length += part_length

    if current_parts:
        chunks.append("\n".join(current_parts))
    return chunks or [""]


def _split_tree_node(node: _TreeNode, limit: int) -> list[str]:
    rendered = _render_tree_node(node)
    if len(rendered) <= limit:
        return [rendered]

    if not node.children:
        return split_text(node.line, limit)

    parts = split_text(node.line, limit) if len(node.line) > limit else [node.line]
    for child in node.children:
        parts.extend(_split_tree_node(child, limit))
    return _pack_tree_parts(parts, limit)


def split_tree_messages(tree_text: str, limit: int = DISCORD_MESSAGE_LIMIT) -> list[str]:
    if limit <= CODE_BLOCK_OVERHEAD:
        raise ValueError("訊息限制不足以容納程式碼塊")

    payload_limit = limit - CODE_BLOCK_OVERHEAD
    tree = _parse_tree(tree_text)
    chunks = (
        _split_tree_node(tree, payload_limit)
        if tree is not None
        else split_text(tree_text, payload_limit)
    )
    return [f"```\n{chunk}\n```" for chunk in chunks]


class RecipeCog(commands.Cog):
    def __init__(self, catalog: ProductCatalog) -> None:
        self.catalog = catalog

    @staticmethod
    def _log_command_input(interaction: discord.Interaction) -> str:
        command_name = str(interaction.data.get("name", "unknown"))
        logger.info(
            "收到指令 /%s | user=%s (%s) | input=%s",
            command_name,
            interaction.user,
            interaction.user.id,
            interaction.data.get("options", []),
        )
        return command_name

    async def _send_report(
        self,
        interaction: discord.Interaction,
        builder: CommandBuilder,
    ) -> None:
        command_name = self._log_command_input(interaction)
        await interaction.response.defer()
        try:
            product, rate = builder()
            tree_text = product.tree(rate)
            resource_text = product.resource(rate)
            result_text = product.result(rate)
        except (RuntimeError, TypeError, ValueError) as error:
            logger.exception("指令 /%s 處理輸入時發生錯誤：%s", command_name, error)
            await interaction.followup.send(f"錯誤：{error}", ephemeral=True)
            return

        for message in split_tree_messages(tree_text):
            await interaction.followup.send(message)
        for title, text in (
            ("=== 基礎資源需求 ===", resource_text),
            ("=== ticket 結果 ===", result_text),
        ):
            for message in split_text(f"{title}\n{text}"):
                await interaction.followup.send(message)

    @app_commands.command(name="product", description="查詢單一產品配方")
    @app_commands.describe(product_rate="格式：Product*rate，例如 copper*30")
    async def product(self, interaction: discord.Interaction, product_rate: str) -> None:
        await self._send_report(
            interaction,
            lambda: product_command_data(product_rate, self.catalog),
        )

    @app_commands.command(name="combo", description="查詢多項產品組合配方")
    @app_commands.describe(product_rates="格式：Product1*rate+Product2*rate")
    async def combo(self, interaction: discord.Interaction, product_rates: str) -> None:
        await self._send_report(
            interaction,
            lambda: combination_command_data(product_rates, self.catalog),
        )

    @app_commands.command(name="solve", description="依產品上限與資源供給最大化 ticket")
    @app_commands.describe(
        targets="目標產品與上限，格式：Product1*rate+Product2*rate；0 表示不限",
        resources="供給資源與數量，格式：Product1*rate+Product2*rate",
    )
    async def solve(
        self,
        interaction: discord.Interaction,
        targets: str,
        resources: str,
    ) -> None:
        await self._send_report(
            interaction,
            lambda: solve_command_data(targets, resources, self.catalog),
        )

    @app_commands.command(name="ids", description="列出所有產品名稱與 ID")
    async def ids(self, interaction: discord.Interaction) -> None:
        command_name = self._log_command_input(interaction)
        await interaction.response.defer()
        try:
            text = ids_command_data(self.catalog)
            messages = split_text(text)
        except (RuntimeError, TypeError, ValueError) as error:
            logger.exception("指令 /%s 處理輸入時發生錯誤：%s", command_name, error)
            await interaction.followup.send(f"錯誤：{error}", ephemeral=True)
            return

        for message in messages:
            await interaction.followup.send(message)


class RecipeBot(commands.Bot):
    def __init__(self, catalog: ProductCatalog | None = None) -> None:
        super().__init__(command_prefix="!", intents=discord.Intents.default())
        self.catalog = catalog if catalog is not None else load_recipes()

    async def setup_hook(self) -> None:
        await self.add_cog(RecipeCog(self.catalog))
        await self.tree.sync()


load_dotenv(Path(__file__).with_name(".env"))
token = os.getenv("TOKEN")
bot = RecipeBot()


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    command_name = str(interaction.data.get("name", "unknown"))
    logger.error(
        "指令 /%s 發生未處理錯誤 | user=%s (%s) | input=%s | error=%s",
        command_name,
        interaction.user,
        interaction.user.id,
        interaction.data.get("options", []),
        error,
        exc_info=error,
    )

    message = "處理指令時發生未預期錯誤，請查看 bot terminal。"
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


@bot.event
async def on_ready() -> None:
    print(f"目前登入身份：{bot.user}")
    await bot.change_presence(activity=discord.CustomActivity(name='/ids | by akatsuki_4379'))

if __name__ == "__main__":
    if not token:
        raise RuntimeError("找不到 TOKEN，請在 bot/.env 設定 TOKEN")
    bot.run(token)
