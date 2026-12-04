from backend.agents.planner import create_plan
from backend.agents.architect import extract_model_field_contract

req = open("req_library.txt", encoding="utf-8").read()
plan = create_plan(req)

print("SAME TEXT:", plan.source_requirement == req)
print("LEN:", len(req), len(plan.source_requirement or ""))
print("REPR START:", repr((plan.source_requirement or "")[:200]))
for c in plan.explicit_constraints:
    print("CONSTRAINT:", c)
print("CONTRACT:", extract_model_field_contract(plan))
