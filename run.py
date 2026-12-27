import os

import uvicorn

if __name__ == "__main__":
    if (
        os.getenv("GENIE_LOCAL") == "1"
        and not os.getenv("OPENAI_API_KEY")
        and os.getenv("GENIE_EXTERNAL_SERVER") != "1"
    ):
        import threading, local_model

        threading.Thread(target=local_model.start, daemon=True).start()
    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "3000")),
        access_log=False,
    )
