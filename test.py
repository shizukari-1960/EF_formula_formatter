import unittest

from bot.bot import (
    combination_command_data,
    ids_command_data,
    parse_product_rates,
    product_command_data,
    solve_command_data,
    split_text,
    split_tree_messages,
)
from main import (
    Product,
    get_product,
    load_recipes,
    resource_requirements,
    solve_ticket_maximizer,
    verify_solution,
)


class RecipeApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = load_recipes()

    def test_loads_external_recipe_catalog(self) -> None:
        self.assertIn("fr_copper_component", self.catalog)
        copper = get_product("copper", self.catalog)
        self.assertEqual(copper.name, "銅")
        self.assertEqual({product.id for product in copper.recipe}, {"copper_ore", "water"})

    def test_resource_requirements_are_available_for_assertions(self) -> None:
        requirements = resource_requirements("copper", target_rate=30, catalog=self.catalog)
        self.assertEqual(requirements["銅礦"], 30)
        self.assertEqual(requirements["水"], 30)

    def test_product_result_accumulates_nested_ticket_paths(self) -> None:
        ticket_product = Product("票品", rate=1, ticket=2)
        left_path = Product("左路徑", rate=1, recipe={ticket_product: 3})
        right_path = Product("右路徑", rate=1, recipe={ticket_product: 4})
        combination = Product("組合", rate=1, recipe={left_path: 1, right_path: 1})

        result = combination.result()

        self.assertIn("票品: 7.00 /分", result)
        self.assertIn("總 ticket: 14.00 票/分", result)

    def test_product_parser_accepts_ids_names_and_combines_duplicates(self) -> None:
        parsed = parse_product_rates("copper*30 + 銅礦*2 + copper*5", self.catalog)

        self.assertEqual(parsed[self.catalog["copper"]], 35)
        self.assertEqual(parsed[self.catalog["copper_ore"]], 2)

    def test_product_parser_rejects_invalid_items(self) -> None:
        for value in ("", "copper", "copper*-1", "copper*nan", "unknown*1"):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    parse_product_rates(value, self.catalog)

    def test_product_command_data_resolves_one_product(self) -> None:
        product, rate = product_command_data("fr_copper_component*1", self.catalog)

        self.assertIs(product, self.catalog["fr_copper_component"])
        self.assertEqual(rate, 1)
        self.assertIn("灼銅組件", product.result(rate))

    def test_combo_command_data_builds_one_high_level_tree(self) -> None:
        combination, rate = combination_command_data(
            "fr_copper_component*1+hx*2",
            self.catalog,
        )

        tree = combination.tree(rate)
        result = combination.result(rate)
        self.assertEqual(combination.name, "配方組合")
        self.assertIn("灼銅組件", tree)
        self.assertIn("重息壤", tree)
        self.assertIn("總 ticket: 124.00 票/分", result)

    def test_solve_command_data_uses_targets_and_supplied_resources(self) -> None:
        solution, rate = solve_command_data(
            "fr_copper_component*1",
            "copper_ore*1000+water*1000+xiranite*1000+xir_gas_natural*1000",
            self.catalog,
        )

        self.assertEqual(rate, 1)
        self.assertIsInstance(solution, Product)
        self.assertGreater(solution.recipe[self.catalog["fr_copper_component"]], 0)
        self.assertIn("總 ticket:", solution.result(rate))

    def test_ids_command_data_contains_name_and_id_pairs(self) -> None:
        ids = ids_command_data(self.catalog)

        self.assertIn("銅: copper", ids)
        self.assertIn("灼銅組件: fr_copper_component", ids)

    def test_tree_messages_are_code_blocks_within_discord_limit(self) -> None:
        tree = "\n".join(f"節點 {index}" for index in range(500))

        messages = split_tree_messages(tree)

        self.assertGreater(len(messages), 1)
        self.assertTrue(all(message.startswith("```\n") for message in messages))
        self.assertTrue(all(message.endswith("\n```") for message in messages))
        self.assertTrue(all(len(message) <= 2000 for message in messages))

    def test_text_split_handles_long_single_line(self) -> None:
        messages = split_text("x" * 4500)

        self.assertEqual([len(message) for message in messages], [2000, 2000, 500])

    def test_solver_accepts_ids_and_verification_is_structured(self) -> None:
        targets = {"fr_copper_component": 1}
        supplied_resources = {
            "copper_ore": 1000,
            "water": 1000,
            "xiranite": 1000,
            "xir_gas_natural": 1000,
        }

        solution = solve_ticket_maximizer(targets, supplied_resources, self.catalog)
        verification = verify_solution(solution, supplied_resources, self.catalog)

        self.assertIsInstance(solution, Product)
        self.assertGreater(solution.recipe[self.catalog["fr_copper_component"]], 0)
        self.assertTrue(verification["within_supply"])
        self.assertIn("requirements", verification)
        self.assertIn("checks", verification)

    def test_exchange_is_capped_by_each_gas_recipe_consumption(self) -> None:
        solid_target = Product(
            "固氣需求",
            rate=30,
            recipe={self.catalog["xir_gas_syn"]: 30},
            ticket=1,
        )
        liquid_target = Product(
            "液氣需求",
            rate=30,
            recipe={self.catalog["xir_gas_synl"]: 30},
            ticket=1,
        )

        solution = solve_ticket_maximizer(
            {solid_target: 30, liquid_target: 30},
            {"xiranite": 0, "water": 1000, "xir_gas_natural": 100},
            self.catalog,
        )

        self.assertAlmostEqual(solution.recipe[solid_target], 30)
        self.assertAlmostEqual(solution.recipe[liquid_target], 30)
        self.assertAlmostEqual(solution.recipe[self.catalog["xiranite_bal"]], 24)
        self.assertAlmostEqual(solution.recipe[self.catalog["xiranite_bal_l"]], 30)

    def test_natural_gas_exchange_prioritizes_solid_gas_recipe(self) -> None:
        solid_target = Product(
            "固氣需求",
            rate=30,
            recipe={self.catalog["xir_gas_syn"]: 30},
            ticket=1,
        )
        liquid_target = Product(
            "液氣需求",
            rate=30,
            recipe={self.catalog["xir_gas_synl"]: 30},
            ticket=1,
        )

        solution = solve_ticket_maximizer(
            {solid_target: 30, liquid_target: 30},
            {"xiranite": 1000, "water": 1000, "xir_gas_natural": 36},
            self.catalog,
        )

        self.assertAlmostEqual(solution.recipe[self.catalog["xiranite_bal"]], 24)
        self.assertAlmostEqual(solution.recipe[self.catalog["xiranite_bal_l"]], 6)


if __name__ == "__main__":
    unittest.main()