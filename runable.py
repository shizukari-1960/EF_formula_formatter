from pprint import pprint
from main import (
    Product,
    get_product,
    load_recipes,
    resource_requirements,
    solve_ticket_maximizer,
    verify_solution,
)

cata = load_recipes()

wl_sc = get_product('wl_sc', cata)
wl_sc_p = get_product('wl_sc_p', cata)
hx = get_product('hx', cata)
fr_copper_component = get_product('fr_copper_component', cata)
xiranite_bal_l = get_product('xiranite_bal_l', cata)
acid_gas = get_product('酸氣', cata)

set1 = Product('set1', 1, recipe= hx*24 + fr_copper_component*14.4 + xiranite_bal_l*44.8 + acid_gas*3.6)

#print(set1.tree(1))
#print(set1.resource(1))

targets = {
    "fr_copper_component": 0,
    "wl_sc_p": 3,
    "wl_sc" : 0,
    'hx':0
}
supplied_resources = {
    "copper_ore": 420,
    "iron_ore": 75,
    "xiranite": 360,
    "xir_gas_natural": 100,
    "lg_fluent_purify_unit": 12
}

solution = solve_ticket_maximizer(targets, supplied_resources, cata)
verification = verify_solution(solution, supplied_resources, cata)

print(solution.resource(1))
print(solution.tree(1))
pprint(verification)