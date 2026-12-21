# MITNC.fyi • GitHub license tracker

[Live dashboard](https://mitnc.fyi/) · [中文看板](https://mitnc.fyi/zh/) · [Methodology](https://mitnc.fyi/about/) · [Snapshot JSON](https://mitnc.fyi/api/v1.json) · [Health](https://mitnc.fyi/api/health)

Does this file match MITNC-1.0? Which repositories changed their license since yesterday? This repository contains the Python verifier and discovery code behind [MITNC.fyi](https://mitnc.fyi/), plus a CLI to answer those questions without a GitHub token.

## Check a file in CI

Run from the checkout with Python 3.12 or 3.13. Use a virtual environment if preferred.

~~~sh
python -m pip install -r requirements.txt
python mitnc.py check collector/reference/MITNC-1.0.txt
python mitnc.py check /path/to/your/LICENSE
~~~

Exit 0 means a normalized MITNC match. Exit 1 means a different label or a runtime failure. Check stderr for errors. The matcher normalizes whitespace and skips recognized copyright lines in the attribution position. A keyword mention alone can produce Variant and does not count. This command only examines the supplied file. Repository eligibility additionally depends on root paths, fork status and the default branch.

## Reproduce the dashboard totals

~~~sh
python mitnc.py fetch monday.json
python mitnc.py stats monday.json
~~~

The snapshot includes former adopters. Filter by license before counting. To inspect the highest-starred active repositories with jq, run

~~~sh
jq -r '.repositories | map(select(.license == "MITNC")) | sort_by(-.stars) | .[:10][] | [.name,.stars,("https://github.com/"+.name+"/blob/"+.head+"/"+.path)] | @tsv' monday.json
~~~

Each row has a GitHub repository ID, owner ID, checked time and commit ID (head). For current matches, evidence.sha256 identifies the license content. The snapshot timestamp is the latest completed check. Individual checks can be older. Use [health](https://mitnc.fyi/api/health) for lightweight polling and save snapshots under fresh filenames. Include the snapshot time in UTC and link to [MITNC.fyi](https://mitnc.fyi/) when quoting counts.

## Build a change feed

Fetch a second snapshot later. Existing files are protected against overwrite.

~~~sh
python mitnc.py fetch tuesday.json
python mitnc.py diff monday.json tuesday.json > changes.csv
~~~

| CSV event | Meaning |
| --- | --- |
| joined / left | Same repository ID, changed MITNC status |
| renamed | Same ID, changed owner or name |
| first_seen | Only present in the newer snapshot, possibly a backfill |
| missing | Only present in the older snapshot, insufficient evidence of an exit |

A rename and a license change can both appear for a single ID. Comparing endpoints misses any transitions in between.

## Run the GitHub collector locally

Supply GH_TOKEN through your environment with read access to public repositories. Keep credentials out of source control. The collector queries GitHub search and GraphQL and stores its progress in .index/github.sqlite. By default it runs for two hours. Set MITNC_HOURS to adjust the duration. Searches and backfills can lag GitHub. An initial partial run is unlikely to match the hosted count.

~~~sh
python -u collector/worker.py
python mitnc.py export local.json
python mitnc.py stats local.json
~~~

## Test or report a discrepancy

~~~sh
python -m unittest discover -s collector
python -m unittest test_cli
~~~

Tests run offline. For a [data issue](https://github.com/derick6/mitnc-fyi/issues), include the public repository URL, default-branch commit SHA, root file path and the UTC time you checked. Never include tokens or private files.

The [reference text](collector/reference/MITNC-1.0.txt) comes from [The Shop at c60939f](https://github.com/the-shop/mitnc/blob/c60939f0d38bcd3368c16680de33d2cf96adb87a/LICENSE). It serves as a comparison fixture. This independent tracker makes no legal determination about a project.

## License

This project is licensed under [MIT + NO CLAUDE (MITNC-1.0)](LICENSE).
