"""Verify the separate paired promotion timing experiment."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from recovery_review import ROOT, TRUST, CLI, MAJORS, verified, check, fields, array, exact, integer, median


def observations(result,major):
    fields(result,"schema admission results")
    exact(result["schema"],"pgchangeproof.promotion-probe/1")
    check(result["admission"] is False)
    raw=result["results"]
    array(raw,12)
    settings={5000:[],250:[]}
    for i,row in enumerate(raw):
        fields(row,"postgres pair retry_ms fence_us promotion_us through_write_us timeline markers")
        check(re.fullmatch(rf"{major}\.[0-9]+",row["postgres"]) and raw[0]["postgres"]==row["postgres"])
        retry=(5000,250,250,5000)[i%4]
        exact([row["pair"],row["retry_ms"],row["timeline"],row["markers"]],[i//2+1,retry,2,[1,2]])
        for k in ("fence_us","promotion_us","through_write_us"):
            integer(row[k],1,120_000_000)
        check(row["fence_us"]+row["promotion_us"]<=row["through_write_us"])
        settings[retry].append(row["promotion_us"])
    return [dict(retry_ms=k,trials=len(values),median_us=median(values),max_us=max(values),
                 over_one_second=sum(x>1_000_000 for x in values)) for k,values in settings.items()]


def review():
    results=[]
    signers=set()
    for major in MAJORS:
        signer,data,digest=verified(ROOT/"promotion-recordings",f"pg{major}.json",TRUST,CLI)
        signers.add(signer)
        summary=observations(data,major)
        results.append(dict(postgres=data["results"][0]["postgres"],sha256=digest,settings=summary))
    check(len(signers)==1)
    return dict(schema="pgchangeproof.promotion-review/1",admission=False,signer=signers.pop(),results=results)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        print(json.dumps(review(),sort_keys=True,indent=2))
    except (ValueError,OSError,AttributeError,KeyError,TypeError,IndexError,RecursionError,
            OverflowError,subprocess.SubprocessError):
        parser.exit(3,"Invalid or missing promotion experiment.\n")
