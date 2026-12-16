from fastapi import FastAPI

app = FastAPI(
    title="TheChosenOne API",
    description="Backend API for TheChosenOne Task Management System",
    version="1.0.0",
)


@app.get("/")
def root():
    return {
        "message": "Welcome to TheChosenOne API",
        "status": "running",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
    }