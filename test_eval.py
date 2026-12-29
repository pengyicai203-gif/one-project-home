from awm_eval import run
r=run(); assert r["ok"] and r["prompt_saved_ratio"]>0
print("eval ok", r["prompt_saved_ratio"])
from awm_eval import GRADED_TASKS, grade
assert grade('{"need":["发票","审批单"]}', GRADED_TASKS[0])["ok"]
assert not grade('{"need":["别的"]}', GRADED_TASKS[0])["ok"]
print("graded ok")
