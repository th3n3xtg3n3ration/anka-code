from setuptools import setup, find_packages

setup(
    name="anka-aios",
    version="0.1.0",
    description="Anka AIOS - Autonomous Software Engineering Platform CLI",
    author="Anka AIOS Team",
    packages=find_packages(),
    python_requires=">=3.9",
    install_requires=[
        "typer>=0.9.0",
        "rich>=13.0.0",
        "pydantic>=2.0.0",
        "prompt-toolkit>=3.0.0",
        "keyring>=24.0.0",
        "numpy>=1.26.0",
    ],
    extras_require={
        "dev": [
            "pytest>=8.0.0",
            "pytest-asyncio>=0.23.0",
        ],
        "api": [
            "fastapi>=0.110.0",
            "uvicorn>=0.29.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "anka = anka.cli.main:main",
        ],
    },
)
