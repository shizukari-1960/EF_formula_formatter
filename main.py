from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

from scipy.optimize import linprog


ProductCatalog = dict[str, "Product"]
DEFAULT_RECIPE_PATH = Path(__file__).with_name("recipes.json")


class Recipe(dict["Product", float]):
    """支援 + 運算子的配方字典。"""

    def __add__(self, other: object) -> "Recipe":
        result = Recipe(self)
        if isinstance(other, Recipe):
            for product, quantity in other.items():
                result[product] = result.get(product, 0) + quantity
        elif isinstance(other, Product):
            result[other] = result.get(other, 0) + 1
        elif isinstance(other, dict):
            for product, quantity in other.items():
                result[product] = result.get(product, 0) + quantity
        else:
            return NotImplemented
        return result


class Product:
    def __init__(
        self,
        name: str,
        rate: float | None = None,
        recipe: Mapping["Product", float] | None = None,
        machine_name: str | None = None,
        machine_power: float = 0.0,
        ticket: float = 0.0,
        product_id: str | None = None,
    ) -> None:
        self.id = product_id or name
        self.name = name
        self.base_rate = rate
        self.recipe = Recipe(recipe or {})
        self.machine_name = machine_name
        self.machine_power = machine_power
        self.ticket = ticket

    @property
    def is_base_resource(self) -> bool:
        return not self.recipe

    def __mul__(self, amount: float) -> Recipe:
        if not isinstance(amount, (int, float)):
            return NotImplemented
        return Recipe({self: amount})

    def _calculate(self, target_rate: float) -> tuple[dict[str, float], float]:
        if self.is_base_resource:
            power = 0.0
            if self.machine_power > 0:
                machine_count = target_rate / self.base_rate if self.base_rate else 1
                power = self.machine_power * math.ceil(machine_count)
            return {self.name: target_rate}, power

        if self.base_rate is None:
            raise ValueError(f"產品 {self.name} 必須具備產出速率以支援機器計算")

        scale = target_rate / self.base_rate
        total = defaultdict(float)
        total_power = self.machine_power * math.ceil(scale)

        for product, quantity in self.recipe.items():
            sub_resources, sub_power = product._calculate(quantity * scale)
            for resource_name, rate in sub_resources.items():
                total[resource_name] += rate
            total_power += sub_power
        return dict(total), total_power

    def resource(self, target_rate: float) -> str:
        total, total_power = self._calculate(target_rate)
        formatted = {name: round(rate, 2) for name, rate in total.items()}
        lines = [f"{name}: {rate} /分" for name, rate in sorted(formatted.items())]
        lines.append(f"總電量: {round(total_power, 2)} Watt")
        return f"{self.name} @ {target_rate} /分:\n" + "\n".join(lines)

    def tree(self, target_rate: float) -> str:
        def render(
            product: Product,
            rate: float,
            prefix: str,
            is_last: bool,
        ) -> list[str]:
            connector = "└ " if is_last else "├ "
            ticket_text = f" | {rate * product.ticket:.2f} 票/分" if product.ticket > 0 else ""

            if product.is_base_resource:
                machine_count = rate / product.base_rate if product.base_rate else 1
                power = product.machine_power * math.ceil(machine_count)
                machine_text = f" ---- {machine_count:.2f} {product.machine_name}" if product.machine_name else ""
                power_text = f" -- {power} Watt" if product.machine_power > 0 else ""
                line = f"{product.name}: {rate:.2f} /分{machine_text}{power_text}{ticket_text}"
            else:
                machine_count = rate / product.base_rate
                power = product.machine_power * math.ceil(machine_count)
                line = (
                    f"{product.name} @ {rate:.2f} /分 ---- {machine_count:.2f} "
                    f"{product.machine_name} -- {power} Watt{ticket_text}"
                )

            lines = [f"{prefix}{connector} {line}" if prefix else f" {line}"]
            child_prefix = prefix + ("    " if is_last else "│ ")
            dependencies = list(product.recipe.items())
            for index, (dependency, quantity) in enumerate(dependencies):
                dependency_rate = quantity * (rate / product.base_rate)
                lines.extend(
                    render(
                        dependency,
                        dependency_rate,
                        child_prefix,
                        index == len(dependencies) - 1,
                    )
                )
            return lines

        return "\n".join(render(self, target_rate, "", True))

    def result(self, target_rate: float = 1.0) -> str:
        ticket_rates: defaultdict[Product, float] = defaultdict(float)

        def collect(product: Product, rate: float) -> None:
            if product.ticket > 0:
                ticket_rates[product] += rate

            if product.is_base_resource:
                return
            if product.base_rate is None:
                raise ValueError(f"產品 {product.name} 必須具備產出速率以計算 ticket")

            scale = rate / product.base_rate
            for dependency, quantity in product.recipe.items():
                collect(dependency, quantity * scale)

        collect(self, target_rate)

        lines = ["產生 ticket 的產品:"]
        total_ticket = 0.0
        for product, rate in sorted(ticket_rates.items(), key=lambda item: item[0].name):
            ticket_rate = rate * product.ticket
            total_ticket += ticket_rate
            lines.append(
                f"{product.name}: {rate:.2f} /分 × {product.ticket:.2f} = {ticket_rate:.2f} 票/分"
            )
        lines.append(f"總 ticket: {total_ticket:.2f} 票/分")
        return "\n".join(lines)


def load_recipes(path: str | Path = DEFAULT_RECIPE_PATH) -> ProductCatalog:
    """從 JSON 載入產品與配方，回傳以產品 ID 索引的 catalog。"""
    recipe_path = Path(path)
    try:
        with recipe_path.open("r", encoding="utf-8") as recipe_file:
            data = json.load(recipe_file)
    except OSError as error:
        raise FileNotFoundError(f"找不到配方檔案: {recipe_path}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"配方 JSON 格式錯誤: {recipe_path}") from error

    entries = data.get("products") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("配方 JSON 必須包含 products 陣列")

    catalog: ProductCatalog = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("products 中的每個項目都必須是物件")

        product_id = entry.get("id")
        name = entry.get("name")
        if not isinstance(product_id, str) or not product_id:
            raise ValueError("每個產品都必須有非空 id")
        if product_id in catalog:
            raise ValueError(f"產品 ID 重複: {product_id}")
        if not isinstance(name, str) or not name:
            raise ValueError(f"產品 {product_id} 缺少非空 name")

        catalog[product_id] = Product(
            name=name,
            rate=entry.get("rate"),
            machine_name=entry.get("machine_name"),
            machine_power=entry.get("machine_power", 0.0),
            ticket=entry.get("ticket", 0.0),
            product_id=product_id,
        )

    for entry in entries:
        product = catalog[entry["id"]]
        recipe_data = entry.get("recipe", {})
        if not isinstance(recipe_data, dict):
            raise ValueError(f"產品 {product.id} 的 recipe 必須是物件")
        for dependency_id, quantity in recipe_data.items():
            if dependency_id not in catalog:
                raise ValueError(f"產品 {product.id} 引用了不存在的配方項目: {dependency_id}")
            if not isinstance(quantity, (int, float)) or isinstance(quantity, bool):
                raise ValueError(f"產品 {product.id} 的配方數量必須是數字")
            product.recipe[catalog[dependency_id]] = float(quantity)

    return catalog


_DEFAULT_CATALOG: ProductCatalog | None = None


def get_default_catalog() -> ProductCatalog:
    """取得預設 recipes.json 的 catalog；讀取只會發生一次。"""
    global _DEFAULT_CATALOG
    if _DEFAULT_CATALOG is None:
        _DEFAULT_CATALOG = load_recipes()
    return _DEFAULT_CATALOG


def get_product(product: Product | str, catalog: Mapping[str, Product] | None = None) -> Product:
    """依產品物件、產品 ID 或唯一顯示名稱取得產品。"""
    if isinstance(product, Product):
        return product
    if not isinstance(product, str):
        raise TypeError("產品必須是 Product 或字串 ID")

    active_catalog = catalog if catalog is not None else get_default_catalog()
    if product in active_catalog:
        return active_catalog[product]

    matches = [candidate for candidate in active_catalog.values() if candidate.name == product]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        ids = ", ".join(candidate.id for candidate in matches)
        raise ValueError(f"產品名稱不唯一: {product}，請使用 ID ({ids})")
    raise ValueError(f"找不到產品: {product}")


def resource_requirements(
    product: Product | str,
    target_rate: float = 1.0,
    catalog: Mapping[str, Product] | None = None,
) -> dict[str, float]:
    """計算指定產率下的基礎資源需求。"""
    resolved_product = get_product(product, catalog)
    requirements = _resource_requirement(resolved_product)
    return {name: amount * target_rate for name, amount in requirements.items()}


def _resource_requirement(product: Product, memo: dict[Product, dict[str, float]] | None = None) -> dict[str, float]:
    if memo is None:
        memo = {}
    if product in memo:
        return memo[product]

    if product.is_base_resource:
        result = {product.name: 1.0}
        memo[product] = result
        return result

    if product.base_rate is None:
        raise ValueError(f"產品 {product.name} 必須具備 rate，才能計算配方係數")

    total = defaultdict(float)
    for dependency, quantity in product.recipe.items():
        dependency_requirements = _resource_requirement(dependency, memo)
        scale = quantity / product.base_rate
        for resource_name, amount in dependency_requirements.items():
            total[resource_name] += amount * scale

    memo[product] = dict(total)
    return memo[product]


def _recipe_output_rate(product: Product, requested_product: Product, target_rate: float) -> float:
    if product is requested_product:
        return target_rate
    if product.is_base_resource or product.base_rate is None:
        return 0.0

    output_rate = 0.0
    for dependency, quantity in product.recipe.items():
        dependency_rate = quantity * target_rate / product.base_rate
        output_rate += _recipe_output_rate(dependency, requested_product, dependency_rate)
    return output_rate


def solve_ticket_maximizer(
    targets: Mapping[Product | str, float | None],
    supplied_resources: Mapping[Product | str, float],
    catalog: Mapping[str, Product] | None = None,
) -> Product:
    """在指定供給下最大化 ticket，回傳代表生產組合的 Product。"""
    active_catalog = catalog if catalog is not None else get_default_catalog()
    resolved_targets: list[tuple[Product, float]] = []
    for target, maximum_rate in targets.items():
        product = get_product(target, active_catalog)
        resolved_targets.append((product, float(maximum_rate) if maximum_rate is not None else 0.0))

    supply_map: dict[str, float] = {}
    for resource, amount in supplied_resources.items():
        product = get_product(resource, active_catalog)
        supply_map[product.name] = float(amount)

    resource_names = sorted(supply_map)
    all_variables = [product for product, _ in resolved_targets]
    exchange_definitions = [
        ("solid", active_catalog.get("xiranite_bal"), active_catalog.get("xir_gas_syn")),
        ("liquid", active_catalog.get("xiranite_bal_l"), active_catalog.get("xir_gas_synl")),
    ]
    exchange_definitions = [
        definition
        for definition in exchange_definitions
        if definition[1] is not None and definition[2] is not None
    ]
    for _, exchange_product, _ in exchange_definitions:
        all_variables.append(exchange_product)

    consumption_by_type: dict[str, list[float]] = {}
    for exchange_type, _, gas_product in exchange_definitions:
        gas_xiranite_requirement = _resource_requirement(gas_product).get("息壤", 0.0)
        consumption_by_type[exchange_type] = [
            _recipe_output_rate(product, gas_product, 1.0) * gas_xiranite_requirement
            for product, _ in resolved_targets
        ]

    coefficient_rows = []
    for product in all_variables:
        requirements = _resource_requirement(product)
        coefficient_rows.append([requirements.get(resource_name, 0.0) for resource_name in resource_names])

    constraints = []
    limits = []
    for resource_index, resource_name in enumerate(resource_names):
        row = [coefficients[resource_index] for coefficients in coefficient_rows]
        if any(abs(value) > 1e-9 for value in row):
            constraints.append(row)
            limits.append(supply_map[resource_name])

    for exchange_index, (exchange_type, exchange_product, _) in enumerate(exchange_definitions):
        exchange_xiranite_output = -_resource_requirement(exchange_product).get("息壤", 0.0)
        consumption = consumption_by_type[exchange_type]
        exchange_limit_row = [-amount for amount in consumption] + [0.0] * len(exchange_definitions)
        exchange_limit_row[len(resolved_targets) + exchange_index] = exchange_xiranite_output
        constraints.append(exchange_limit_row)
        limits.append(0.0)

    bounds = []
    for index, (product, upper_limit) in enumerate(resolved_targets):
        if upper_limit > 0:
            bounds.append((0.0, upper_limit))
            continue

        bound = 1e6
        for resource_index, resource_name in enumerate(resource_names):
            coefficient = coefficient_rows[index][resource_index]
            if coefficient > 1e-9:
                supply_value = supply_map[resource_name]
                if resource_name == "息壤" and "息壤氣(天然)" in supply_map:
                    supply_value += 1.25 * supply_map["息壤氣(天然)"]
                bound = min(bound, supply_value / coefficient)
        bounds.append((0.0, bound))

    for _, _, _ in exchange_definitions:
        bounds.append((0.0, supply_map.get("息壤氣(天然)", 0.0)))

    if not constraints:
        best_product = max(resolved_targets, key=lambda item: item[0].ticket)[0]
        return Product("生產組合1", 1, recipe={best_product: 1e6}, machine_name="組合求解器")

    active_constraints = list(constraints)
    active_limits = list(limits)
    objective = [-product.ticket for product, _ in resolved_targets] + [0.0] * len(exchange_definitions)
    result = linprog(objective, A_ub=active_constraints, b_ub=active_limits, bounds=bounds, method="highs")
    if not result.success:
        raise RuntimeError(f"求解失敗: {result.message}")

    active_constraints.append(objective)
    active_limits.append(result.fun + 1e-9)

    for exchange_index in range(len(exchange_definitions)):
        exchange_objective = [0.0] * len(all_variables)
        exchange_objective[len(resolved_targets) + exchange_index] = -1.0
        result = linprog(
            exchange_objective,
            A_ub=active_constraints,
            b_ub=active_limits,
            bounds=bounds,
            method="highs",
        )
        if not result.success:
            raise RuntimeError(f"求解失敗: {result.message}")
        active_constraints.append(exchange_objective)
        active_limits.append(result.fun + 1e-9)

    recipe = {
        product: float(rate)
        for product, rate in zip(all_variables, result.x)
        if rate > 1e-9
    }
    return Product("生產組合1", 1, recipe=recipe, machine_name="組合求解器")


def verify_solution(
    solution: Product,
    supplied_resources: Mapping[Product | str, float],
    catalog: Mapping[str, Product] | None = None,
) -> dict[str, Any]:
    """回傳可供測試斷言的結構化供給檢查結果，不直接輸出文字。"""
    active_catalog = catalog if catalog is not None else get_default_catalog()
    normalized_supply: dict[str, float] = {}
    for resource, amount in supplied_resources.items():
        product = get_product(resource, active_catalog)
        normalized_supply[product.name] = float(amount)

    total_requirements = defaultdict(float)
    for product, rate in solution.recipe.items():
        requirements = _resource_requirement(product)
        for resource_name, amount in requirements.items():
            total_requirements[resource_name] += amount * rate

    checks: dict[str, dict[str, float | str | None]] = {}
    within_supply = True
    for resource_name, required in sorted(total_requirements.items()):
        supplied = normalized_supply.get(resource_name)
        if supplied is None:
            checks[resource_name] = {"required": required, "supplied": None, "status": "無限"}
            continue
        status = "OK" if required <= supplied + 1e-9 else "超出"
        within_supply = within_supply and status == "OK"
        checks[resource_name] = {"required": required, "supplied": supplied, "status": status}

    return {
        "requirements": dict(total_requirements),
        "supply": normalized_supply,
        "checks": checks,
        "within_supply": within_supply,
    }


def format_verification_report(solution: Product, verification: Mapping[str, Any]) -> str:
    """將 solve/verify 結果格式化成適合 CLI 顯示的文字。"""
    lines = ["=== 組合樹 ===", solution.tree(1), "", "=== 基礎資源需求 ===", solution.resource(1), "", "=== 供給檢查 ==="]
    for resource_name, check in sorted(verification["checks"].items()):
        supplied = check["supplied"]
        if supplied is None:
            lines.append(f"{resource_name}: 需求={check['required']:.3f}, 供給=無限, OK")
        else:
            lines.append(
                f"{resource_name}: 需求={check['required']:.3f}, "
                f"供給={supplied:.3f}, {check['status']}"
            )
    return "\n".join(lines)


__all__ = [
    "DEFAULT_RECIPE_PATH",
    "Product",
    "ProductCatalog",
    "Recipe",
    "format_verification_report",
    "get_default_catalog",
    "get_product",
    "load_recipes",
    "resource_requirements",
    "solve_ticket_maximizer",
    "verify_solution",
]