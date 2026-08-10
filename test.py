import unittest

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