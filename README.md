# pm-snapshot

Hourly snapshot of public Polymarket market data from the Gamma API (`gamma-api.polymarket.com/events`).

- `fetch.py` (standard library only) takes the top 300 open events by 24-hour volume plus the top events of a few topic tags,
  keeps scalar fields, and writes `latest.json` and `sample-event.json`.
- `.github/workflows/snapshot.yml` runs it every hour and force-pushes the result to the `data` branch as a single commit.
  The branch therefore holds only the latest snapshot; consumers keep their own history.

Read the latest snapshot:

```
GET https://api.github.com/repos/<owner>/pm-snapshot/contents/latest.json?ref=data
Accept: application/vnd.github.raw+json
```

Data © Polymarket; market prices are implied probabilities, not forecasts by this repository.
