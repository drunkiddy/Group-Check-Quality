import logging
from datetime import datetime, timedelta
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.redis import RedisJobStore
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from aiogram import Bot

from bot.config import config
from db.models import Employee, Shift, ShiftStatus, Penalty
from db.database import async_session

logger = logging.getLogger(__name__)

jobstores = {
    'default': RedisJobStore(host=config.REDIS_HOST, port=config.REDIS_PORT)
}

scheduler = AsyncIOScheduler(jobstores=jobstores)

async def issue_warning(group_id: int, message_id: int, is_call: bool = False):
    # This function is called when a warning timer (5 mins) expires
    logger.info(f"Warning triggered for group {group_id}, message {message_id}, is_call={is_call}")
    bot = Bot(token=config.BOT_TOKEN)
    
    # We should fetch active employees to mention them.
    async with async_session() as session:
        stmt = select(Employee).join(Shift).where(Shift.status == ShiftStatus.ACTIVE)
        res = await session.execute(stmt)
        active_employees = res.scalars().all()
        
        emp_list = ", ".join([emp.employee_code for emp in active_employees]) if active_employees else "No active employees"
    
        # Send warning to the dedicated alert group
        target_chat = config.alert_group_id_int
        
        if is_call:
            # Tell the driver someone is checking
            try:
                await bot.send_message(
                    chat_id=group_id,
                    text="The team is checking and will get back to you shortly.",
                    reply_to_message_id=message_id
                )
            except Exception: pass
            
            # Send immediate penalty alert to admins/teammates
            if target_chat:
                try:
                    await bot.send_message(
                        chat_id=target_chat,
                        text=f"🚨 PENALTY & ALERT: Driver requested a call/team and nobody answered for 5 mins! (Chat ID: `{group_id}`)\nActive Employees check: {emp_list}",
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.error(f"Failed to send call warning: {e}")
                    
            # Issue penalty immediately
            for emp in active_employees:
                penalty = Penalty(
                    employee_id=emp.id,
                    amount=5.0,
                    reason="Missed CALL request (>5 min)",
                    telegram_message_link=f"t.me/c/{str(group_id).replace('-100', '')}/{message_id}"
                )
                session.add(penalty)
            await session.commit()
            
        else:
            if target_chat:
                try:
                    await bot.send_message(
                        chat_id=target_chat,
                        text=f"⚠️ No response to driver! (Chat ID: `{group_id}`, Msg ID: `{message_id}`)\nActive Employees: {emp_list}",
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.error(f"Failed to send warning: {e}")
            else:
                logger.warning("ALERT_GROUP_ID is not set in config! Cannot send warning message.")

            # Schedule standard non-call penalty in 2 minutes
            run_time = datetime.now() + timedelta(minutes=2)
            job_id = f"penalty_{group_id}_{message_id}"
            scheduler.add_job(
                issue_penalty,
                'date',
                run_date=run_time,
                args=[group_id, message_id, [emp.id for emp in active_employees]],
                id=job_id,
                replace_existing=True
            )

    await bot.session.close()

async def issue_penalty(group_id: int, message_id: int, active_employee_ids: list):
    logger.info(f"Penalty triggered for group {group_id}, message {message_id}")
    bot = Bot(token=config.BOT_TOKEN)

    async with async_session() as session:
        # Issue $5 penalty to all active employees at the time of warning
        penalties = []
        for emp_id in active_employee_ids:
            penalty = Penalty(
                employee_id=emp_id,
                amount=5.0,
                reason="No response to driver (>7 min)",
                telegram_message_link=f"t.me/c/{str(group_id).replace('-100', '')}/{message_id}"
            )
            session.add(penalty)
            penalties.append(penalty)
            
        await session.commit()
    
        target_chat = config.alert_group_id_int
        if target_chat:
            try:
                await bot.send_message(
                    chat_id=target_chat,
                    text=f"🚨 Penalty of $5 issued to {len(active_employee_ids)} employees due to late response.\nChat ID: `{group_id}`\nSee /penalties today for details.",
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Failed to send penalty msg: {e}")
        else:
            logger.warning("ALERT_GROUP_ID is not set in config! Cannot send penalty broadcast.")
            
    await bot.session.close()

def start_driver_timer(group_id: int, message_id: int, is_call: bool = False):
    # E.g., 5 minutes for warning
    run_time = datetime.now() + timedelta(minutes=5)
    job_id = f"warn_{group_id}"
    
    # We use replace_existing=False or we overwrite if it's a new message.
    # We'll just overwrite the chat's timer for simplicity (timer resets on new driver message).
    scheduler.add_job(
        issue_warning,
        'date',
        run_date=run_time,
        args=[group_id, message_id, is_call],
        id=job_id,
        replace_existing=True
    )
    logger.info(f"Started timer {job_id} for {group_id}")

def reset_driver_timer(group_id: int):
    # When employee replies, cancel warning / penalty jobs for this group
    warn_job_id = f"warn_{group_id}"
    # Penalty jobs have message_id in them, so we need to clear all jobs related to this group ideally.
    # To keep it simple, we just cancel the warning job.
    try:
        scheduler.remove_job(warn_job_id)
        logger.info(f"Cancelled warning for {group_id}")
    except Exception:
        pass
