import asyncio
import logging
import os
from aiohttp import web

from aiogram import Bot, Dispatcher
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.config import config
from bot.middlewares.db import DbSessionMiddleware

from bot.handlers import admin, drivers, shifts
from bot.services.scheduler import scheduler

async def health_check(request):
    return web.Response(text="Bot is running!")

async def start_web_server():
    app = web.Application()
    app.router.add_get('/', health_check)
    app.router.add_get('/health', health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8000))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logging.info(f"Dummy web server started on port {port}")

async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    # DB Connection Setup
    engine = create_async_engine(config.async_database_url, echo=False)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    bot = Bot(token=config.BOT_TOKEN)
    dp = Dispatcher()

    # Debug middleware to print raw updates
    @dp.message.outer_middleware()
    async def debug_outer(handler, event, data):
        logging.info(f"RAW UPDATE: chat_type={event.chat.type} text={repr(event.text)}")
        return await handler(event, data)

    # Pass the session into handlers via dependency injection
    dp.update.middleware(DbSessionMiddleware(session_pool=session_maker))

    dp.include_routers(admin.router, shifts.router, drivers.router)
    
    # Start the JobStore Scheduler
    scheduler.start()

    # Start the dummy web server
    await start_web_server()

    logging.info("Starting Dispatch Monitor Bot...")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
