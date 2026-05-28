# Renaiss Card Scan Skill

Thin Codex skill for calling the Renaiss card scanner API.

Default API base:

```text
https://renaissscan.zeabur.app
```

## Install

With Codex skill installer, install this repository:

```text
https://github.com/Gavinzip/card_scan_skill.git
```

Manual install:

```bash
mkdir -p ~/.codex/skills
git clone https://github.com/Gavinzip/card_scan_skill.git ~/.codex/skills/renaiss-card-scan
```

## Use

Health check:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py health
```

Recognize one card:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py recognize /absolute/path/to/card.jpg
```

Save full JSON:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py recognize /absolute/path/to/card.jpg \
  --json-out /tmp/card_scan_result.json
```

AI advice is opt-in only:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py recognize /absolute/path/to/card.jpg \
  --ai-analysis
```

Override API base:

```bash
CARD_SCAN_API_BASE=http://127.0.0.1:8080 \
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py health
```

## Scope

The skill does not scrape SNKRDUNK, PriceCharting, or render posters locally by default. Recognition, SNKR product metadata, prices, posters, and optional AI advice should be handled by server-side APIs.

