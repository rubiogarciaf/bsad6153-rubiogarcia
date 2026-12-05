# League Lens

Live website: https://league-lens.onrender.com

Read-only champion research dashboard with instructor sign-in and a database-grounded freshness chatbot.

Run with `python -m streamlit run app/streamlit_app.py` after installing requirements.txt.
Configure APP_DATABASE_URL privately using the app_reader database account.
Configure APP_PASSWORD, GROQ_API_KEY, and GROQ_MODEL privately in Render to enable the signed-in chatbot.
Optional GROQ_PRICE_INPUT_PER_MTOK and GROQ_PRICE_OUTPUT_PER_MTOK configure cost estimates.
Never commit the private .env file or credentials.

This release branch contains the website and its tests. Coursework and ingestion remain on their own branches.
Run tests with `python -m unittest discover -s tests`.
