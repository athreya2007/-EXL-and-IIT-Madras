# ClaimsAI

High-throughput CMS NCCI claims auditing engine (`2026Q4` active + live `2027Q1` hot reload) with a **Smart Rule Studio**, local **Policy RAG**, and an on-demand **Gemini Copilot**.

---

## 1. Run the Dashboard

```powershell
python -m uvicorn api.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

---

## 2. Run the 1M-Line Benchmark

Evaluates **1,000,000 claim lines** with a live mid-stream `2027Q1` hot reload at line 400k (target `< 60s`, `0` dropped lines):

```powershell
python benchmarks/bench_1m_lines.py
```

---

## 3. Run Tests

Checks edit accuracy (`Precision = 1.0`, `Recall = 1.0`, `F1 = 1.0`), temporal hot reload, Rule Studio, Policy RAG, Gemini Copilot, and API routes:

```powershell
python -m pytest -v
```

---

## 4. Enable Live Gemini AI (Optional)

Everything works offline by default with deterministic fallbacks. To use live Gemini calls, create a `.env` file in the project root:

```env
GEMINI_API_KEY=your-key-here
GEMINI_MODEL=gemini-4-hydrogen
GEMINI_EMBED_MODEL=gemini-embedding-001
```

Then restart the server.

---

## 5. Rebuild Data / Frontend (Only If Needed)

```powershell
# Re-normalize CMS files in docs/ -> data/processed/
python scripts/prepare_data.py

# Re-index policy docs -> data/qdrant_local/
python scripts/seed_policy_rag.py

# Rebuild React frontend -> frontend/dist/
cd frontend; npm install; npm run build
```

---

## Latest Benchmark & Test Results

| Metric | Result |
|---|---|
| **Precision** | **1.0000** (`TP=27`, `FP=0`) |
| **Recall** | **1.0000** (`TP=27`, `FN=0`) |
| **F1 Score** | **1.0000** |
| **Test Suite (`pytest`)** | **66 / 66 passed** (`28.73s`) |
| **1M-Line Runtime** | **19.72 s** standalone (`27.92 s` under full load, SLA `< 60 s`) |
| **Throughput** | **50,713 lines/sec** standalone (`35,813 lines/sec` under full load) |
| **Fired Edits (1M lines)** | **160,104** (`PTP: 95,108`, `MUE: 64,996`) |
| **Dropped Lines (Live `2027Q1` Reload)** | **0** |
| **DOS Quarter Routing** | `2026Q4`: `642,784` \| `2027Q1`: `357,216` |

