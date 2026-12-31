# Déneigement API

Public REST API for overnight winter street parking in **La Prairie, Quebec**: is parking allowed in the streets tonight, and on which side?

- Documentation: https://api.010501.xyz/deneigement/ ([français](https://api.010501.xyz/deneigement/fr/))
- Base URL: `https://api.010501.xyz/deneigement/v1`
- OpenAPI 3.1: [`web/openapi.json`](web/openapi.json)

JSON, no API key, CORS enabled.

```console
$ curl https://api.010501.xyz/deneigement/v1/cities/la-prairie/tonight
{
  "city": "la-prairie",
  "night": "2026-12-31",
  "starts_at": "2026-12-31T00:00:00-05:00",
  "ends_at": "2026-12-31T07:00:00-05:00",
  "active": false,
  "status": "allowed",
  "parking_allowed": true,
  "side": "odd",
  "checked_at": "2026-12-30T18:10:00-05:00",
  "next_check_at": "2026-12-31T18:10:00-05:00"
}
```

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/cities/la-prairie/tonight` | Current night (00:00–07:00) or the next one, with `next_check_at` |
| GET | `/cities/la-prairie/nights/{date}` | A specific night, by the date of its morning (`YYYY-MM-DD`) |
| GET | `/cities/la-prairie/nights?limit=30` | Checked nights, most recent first (1–150) |
| GET | `/cities` | Supported cities, with time zone, season and source |
| GET | `/health` | Service health (`503` if no check in the last 30 hours during the season) |

`status` is one of `allowed`, `prohibited`, `pending`, `unknown`, `off_season`. `side` is `even` or `odd` (address parity, matching the day of `night`) and is only set when parking is allowed. Errors use `{"error": {"code": "...", "message": "..."}}`.

## How it works

The City of La Prairie publishes the overnight parking decision on its snow-removal information line (450 444-5999), updated every day from 18:00 during the season (December 1 to April 1). A nightly job, not included in this repository, calls the line at 18:10 (retries at 18:40 and 19:30), transcribes the message and writes the result to a data file. This server only reads that file and answers requests according to the current time.

Data file (`DENEIGEMENT_DATA`), one entry per night keyed by the date of its morning; `checked_at` is a Unix timestamp:

```json
{
  "version": 1,
  "published_at": 1798672393,
  "nights": {
    "2026-12-31": { "status": "allowed", "checked_at": 1798672200 }
  }
}
```

`status` in the file is `allowed`, `prohibited` or `unknown`. `pending` and `off_season` are computed by the server.

## Running

Python 3.11+, standard library only.

```console
$ DENEIGEMENT_DATA=examples/data.json python3 server.py
deneigement-api 1.0.0: 127.0.0.1 port 8990, data examples/data.json
$ curl http://127.0.0.1:8990/deneigement/v1/cities/la-prairie/tonight
```

| Variable | Default | |
| --- | --- | --- |
| `DENEIGEMENT_DATA` | `data/la-prairie.json` | Data file |
| `DENEIGEMENT_HOST` | `127.0.0.1` | Listen addresses, comma-separated |
| `DENEIGEMENT_PORT` | `8990` | Listen port |
| `DENEIGEMENT_BASE_URL` | `https://api.010501.xyz` | Public URL used in links |

A hardened systemd unit is in [`deploy/deneigement-api.service`](deploy/deneigement-api.service). Run it behind a TLS reverse proxy.

Tests: `python3 -m unittest discover -s tests`

## Disclaimer

Unofficial service, not affiliated with the City of La Prairie. The City's message and [laprairie.ca](https://www.laprairie.ca) are authoritative. Some streets remain prohibited even when parking is allowed.

## License

[MIT](LICENSE)
