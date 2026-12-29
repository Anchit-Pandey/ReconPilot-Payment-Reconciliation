"""Evaluate exception detection on labeled synthetic scenarios, not model accuracy."""
import json
from pathlib import Path
from .demo import AS_OF, load_demo
from .engine import reconcile,Policy

def evaluate():
    target=Path(__file__).resolve().parents[1]/"sample"
    labels=json.loads((target/"labels.json").read_text())
    truth={tuple(x) for item in labels["scenarios"] for x in item["expected"]}
    report=reconcile(load_demo(target),Policy(),AS_OF)
    pred={(f["code"],f["entity"]) for f in report["findings"]}
    tp,fp,fn=len(pred&truth),len(pred-truth),len(truth-pred)
    precision=tp/(tp+fp) if tp+fp else 0
    recall=tp/(tp+fn) if tp+fn else 0
    f1=2*precision*recall/(precision+recall) if precision+recall else 0
    return {"dataset":"bundled synthetic scenario oracle (not real merchant data)",
            "scenario_count":len(labels["scenarios"]),"expected_exception_count":len(truth),
            "true_positive":tp,"false_positive":fp,"false_negative":fn,
            "precision":precision,"recall":recall,"f1":f1,
            "false_positives":sorted(pred-truth),"false_negatives":sorted(truth-pred)}
if __name__=="__main__": print(json.dumps(evaluate(),indent=2))
