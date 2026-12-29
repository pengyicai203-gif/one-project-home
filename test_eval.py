from awm_eval import run
r=run(); assert r["ok"] and r["prompt_saved_ratio"]>0
print("eval ok", r["prompt_saved_ratio"])
