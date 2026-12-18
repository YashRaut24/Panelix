# Panelix

Panelix is an adaptive, AI-assisted interview practice platform. A candidate chooses a role, level, question limit, and rubric focus, then answers one question at a time while technical and communication evaluators analyze each response.

The app turns repeated practice into a persistent coaching record with session history, overall and sub-scores, ideal answers, and a seven-day improvement plan.

## Problem

Candidates often practice interview questions without specific, consistent feedback. General advice does not identify the exact missed points in a technical answer or separate communication quality from technical correctness. Panelix addresses this by storing the interview state, evaluating answers against a role-specific rubric, routing to follow-ups or harder questions, and producing an evidence-based final report.

## Agent roles

- **Interviewer** asks questions from the active rubric and avoids repeating topics. It uses the selected focus for the first question and weak answers can trigger a follow-up.
- **Technical Evaluator** scores each answer against the rubric, identifies missed points, and proposes an ideal answer.
- **HR Agent** separately evaluates structure, clarity, and confidence.
- **Coach** reviews the complete transcript and evaluator notes, then produces strengths, weaknesses, ideal answers, an overall score, and a seven-day plan.
- **Orchestrator** runs both evaluators in parallel, persists notes and routing signals, and asks the Interviewer for the next question.

## Features

- Backend, frontend, and AI intern rubrics
- Role, level, question count, and topic focus setup
- Interview chat with a per-question timer
- Typing, loading, retry, validation, and empty states
- MongoDB-backed session and report persistence
- Session history with finished/in-progress states and Recharts progress visualization
- Report generation with scores, strengths, weaknesses, ideal answers, and practice plans
- Terminal interview and evaluation tools

## Screenshots

### Interview setup

![Panelix interview setup](docs/screenshots/setup.png)

### Interview chat

![Panelix interview chat](docs/screenshots/interview-chat.png)

### Interview report

![Panelix interview report](docs/screenshots/report.png)

## Setup

### Prerequisites

- Python 3.11 or later
- Node.js 20 or later
- MongoDB running locally or a MongoDB connection string
- A Groq API key for live LLM responses

### Backend

Copy the environment template and set local values:

```powershell
Copy-Item .env.example .env
```

The server supports `MONGODB_URI`, `MONGODB_DATABASE`, `GROQ_API_KEY`, and `GROQ_MODEL` (plus `OPENAI_API_KEY` / `OPENAI_MODEL` fallback). MongoDB defaults to `mongodb://localhost:27017` and the database defaults to `panelix`.

Create or activate the existing virtual environment and install dependencies:

```powershell
server\venv\Scripts\python.exe -m pip install -r server\requirements.txt
```

Start the API:

```powershell
server\venv\Scripts\python.exe -m uvicorn server.main:app --reload
```

The health endpoint is available at `http://127.0.0.1:8000/health`.

### Docker Compose (Full Stack + MongoDB)

Copy `.env.example` to `.env`, set `GROQ_API_KEY` and `AUTH_SECRET`, then build and start the full stack:

```powershell
docker compose up --build
```

The app (built React SPA + FastAPI `/api`) runs at `http://localhost:8000`.

### Frontend

```powershell
cd client
npm install
npm run dev
```

The Vite app runs at `http://localhost:5173` and proxies `/api` to `http://127.0.0.1:8000`.

Useful frontend commands:

```powershell
npm test
npm run build
npm run lint
```

## Terminal interview

Run the full interactive flow:

```powershell
server\venv\Scripts\python.exe -m server.interviewer_cli --role "backend intern" --difficulty medium --max-questions 10 --focus "Balanced interview"
```

Type `/quit` to end early (if at least one answer was submitted, a Coach report is generated). Use `--rubric` to select another rubric JSON file, `--focus` to target a rubric criterion, `--user-email` to link the session to a registered account in MongoDB, or `--no-persist` to skip saving to MongoDB.

## API

- `POST /api/sessions` creates a session
- `POST /api/sessions/{id}/answer` submits an answer
- `POST /api/sessions/{id}/finish` generates and stores the Coach report
- `GET /api/sessions/{id}/report` retrieves a report
- `GET /api/sessions` lists session summaries

Session creation accepts `role`, `difficulty`, `max_questions`, `focus`, and `rubric_name`. The available rubric names are `backend_intern`, `frontend_intern`, and `ai_intern`.

## Evaluation

The backend-intern calibration set contains 15 samples:

- 5 strong answers
- 5 average answers
- 5 weak answers
- 5 topics: API design, data modeling, debugging, testing, and password security

The dataset is stored at `server/evaluation_sets/backend_intern.json`.

Validate the dataset structure and category split:

```powershell
server\venv\Scripts\python.exe -m unittest server.tests.test_evaluation_dataset
```

Run the live evaluation calibration script:

```powershell
server\venv\Scripts\python.exe -m server.evaluate_dataset
```

The script:

1. evaluates all 15 samples;
2. checks the intended ordering: strong mean score > average mean score > weak mean score;
3. evaluates one identical answer five times; and
4. passes consistency when the repeated score range is no more than one point.

Use `--repeat-sample-id` and `--max-score-range` to change repeat behavior. Live calibration requires `GROQ_API_KEY`; mocked evaluator checks cover ordering and consistency without making API calls.

## Validation results

- Backend test suite: 37 tests passing
- Frontend production build: passing
- Frontend lint: passing
- Evaluation dataset integrity: 15 samples, split 5 strong / 5 average / 5 weak
- Prompt tuning: technical, communication, and Coach prompts use explicit score anchors and evidence requirements
