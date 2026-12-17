# Python async guide

Python asynchronous programs use `async def` to declare coroutine functions. Call a coroutine with `await` inside another coroutine. The `asyncio.gather` function runs multiple awaitable operations concurrently and returns results in input order. Use asynchronous code for I/O-bound workloads such as network calls, not for CPU-heavy calculations.
