import asyncio
from .storage import maintain_partitions

if __name__ == "__main__":
    asyncio.run(maintain_partitions())
