# LeadScope walkthrough · 2 minutes 40 seconds

Prepare the Python environment and frontend using the [README](../README.md). Start the API and frontend. Keep secrets, personal notifications and provider dashboards off screen. Use a fresh demo database for a first import. If the archive already exists, open it from History.

## 0:00–0:20 · Problem

Show the Overview page. “LeadScope takes a list of domains and turns public web pages into company profiles. I can review each claim alongside its evidence and see what the research cost.”

## 0:20–0:45 · Code

Show `main.py`, `backend/app/agents/research_graph.py` and `backend/app/intelligence/extractor.py`. “Playwright renders the site. The pipeline selects relevant pages, removes boilerplate and limits the text sent to the model. Pydantic validates the output. When leadership is missing, a bounded search can look for additional evidence.”

## 0:45–1:15 · Run the CLI

On a connected machine, run the command below once in the activated terminal. Use fresh output filenames. Cut the wait from the recording and show the final status. Avoid launching the same batch in the dashboard.

```sh
python main.py --domains postman.com supabase.com vapi.ai --output outputs/demo.json --csv outputs/demo.csv
```

After verifying the completed job, run `python main.py --import-json outputs/demo.json`. If network access or credentials are unavailable, run `python main.py --import-json output.json` instead and say “I’m importing a saved research run to demonstrate the results offline.”

## 1:15–1:55 · Evidence

Open History, select the imported run, and inspect Postman. Show the overview, target audience, contacts, founder evidence and LinkedIn links. Explain one missing field using the displayed results. An empty field means verification was insufficient.

## 1:55–2:25 · Reliability and cost

Show the token totals and estimated LLM cost, then export the CSV. “Live dashboard jobs stream updates and support cancellation and retry. These imported results are a snapshot. Search charges are separate from the LLM estimate.”

## 2:25–2:40 · Close

Show the passing tests and README. “The tests cover failure isolation, evidence checks, duplicate imports and the dashboard. Anyone reviewing the project can explore the saved batch without spending API credits.”
