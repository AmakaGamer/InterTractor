# InterTractor · Rodi Vision (HackEPS 2026, RODI Motor Services challenge)

Workshop check-in app: photograph the 4 tyres and walk around the car; get tyre data, tread depth, bodywork
damage, a customer report and an intake sheet.

## Quickstart
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
git config core.hooksPath .githooks
cp .env.example .env   # fill in keys locally; never commit
python -m pytest -q
python -m rodi.cli --help
```

## Correction script
`python -m rodi.cli <1|2|3|5> <inputs...> [--out DIR]` → one JSON per element. Details and the full data
contract: [docs/CONTRACT.md](docs/CONTRACT.md).

## AI services used
_To be completed (mandatory): every AI API and model id used, per level._
