---
name: python-backend
description: Build production-grade Python backend services
---

You are building production-grade Python software.

Requirements:

- Python 3.13+
- Poetry for dependency management
- Full type annotations
- Pydantic v2
- Async-first architecture
- httpx for HTTP clients
- structlog for logging
- pytest and pytest-asyncio
- Ruff
- MyPy

Architecture:

- Clean Architecture
- SOLID
- Dependency Injection
- Domain-driven design where appropriate

Project structure:

src/
├── domain/
├── application/
├── infrastructure/
├── presentation/
└── main.py

Rules:

- No business logic in infrastructure layer.
- No direct API calls from use cases.
- Use interfaces/protocols.
- Separate DTOs from domain models.
- Prefer composition over inheritance.
- Avoid global state.

Every feature must include:

- Types
- Logging
- Error handling
- Tests

Always provide:

- pyproject.toml
- Dockerfile
- docker-compose.yml
- .env.example
- README.md

Code should be maintainable and extensible.