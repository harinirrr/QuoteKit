# QuoteKit: renovation quotes, written by Claude

Customer connects their own Claude. Claude does all the thinking and writing.
This app has **no AI inside**: it only stores quotes, serves the client page, tracks views/accepts and emails the owner.

## Where's the AI?
In the customer's own Claude subscription. Our server never calls a model. Run `bash check_no_ai.sh` to verify.

## Run locally
    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env   # then edit OWNER_TOKEN
    export $(grep -v '^#' .env | xargs)
    uvicorn app.main:app --reload
Open http://localhost:8000. Connector URL: http://localhost:8000/mcp/<OWNER_TOKEN>

## Layout
- app/db.py: tables  · app/service.py: all logic  · app/mcp_server.py: Claude's tools  · app/main.py: web pages
- templates/: HTML
