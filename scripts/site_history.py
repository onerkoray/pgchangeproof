"""Recompute the two built-in lab projects from signed Docker receipts at build time."""

import matrix_120
import matrix_140
import matrix_150
import matrix_160
import matrix_170
import matrix_180
import matrix_190
import matrix_200
import matrix_210
import matrix_220
import matrix_230
import matrix_240


def samples():
    rows = []
    for scenario in ("index_loss","additive"):
        report = matrix_120.replay("docker",scenario,None)["report"]
        rows.append(dict(project="catalog", event="lab", version="1.2.0",
                         scenario=scenario.replace("_"," "),migration=report["input_sha256"],
                         policy=report["policy_sha256"], verdict=report["verdict"],
                         states=[v["effective"] for v in report["versions"]],
                         risks=[v["analysis"]["risk"]["score"] for v in report["versions"]],
                         archives=[v["archive_sha256"] for v in report["versions"]]))
    for version, source in [("1.4.0",matrix_140),("1.5.0",matrix_150),("1.6.0",matrix_160),("1.7.0",matrix_170),("1.8.0",matrix_180),("1.9.0",matrix_190),("2.0.0",matrix_200),("2.1.0",matrix_210),("2.2.0",matrix_220),("2.3.0",matrix_230),("2.4.0",matrix_240)]:
        for scenario in ("rejected","accepted"):
            outcome = source.replay(scenario)
            rows.append(dict(project="orders",event="lab",version=version,
                             scenario="Backfill first" if scenario=="accepted" else "Constraint first",
                             migration=outcome["input"],policy=outcome["policy"],verdict=outcome["verdict"],
                             states=[v["effective"] for v in outcome["versions"]],
                             risks=[v["risk"] for v in outcome["versions"]],
                             archives=[v["digest"] for v in outcome["versions"]]))
    return rows
