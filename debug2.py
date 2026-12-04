from types import SimpleNamespace
from backend.agents.planner import extract_explicit_constraints
from backend.agents.architect import extract_model_field_contract

req = open("req_library.txt", encoding="utf-8-sig").read().strip()
plan = SimpleNamespace(source_requirement=req,
                       explicit_constraints=extract_explicit_constraints(req))
print("ORIGINAL:", extract_model_field_contract(plan))
plan.source_requirement = req.replace("\u2981", "-")
print("DASH    :", extract_model_field_contract(plan))
