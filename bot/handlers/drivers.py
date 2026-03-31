import logging
from aiogram import Router, F, types
from aiogram.filters import Filter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.models import Employee, Shift, ShiftStatus
from bot.services.scheduler import start_driver_timer, reset_driver_timer

router = Router()
logger = logging.getLogger(__name__)

CALL_KEYWORDS = ["call", "phone", "number", "позвон", "звон", "набер", "team"]

async def is_employee(user_id: int, session: AsyncSession) -> bool:
    stmt = select(Employee).where(Employee.telegram_id == user_id)
    res = await session.execute(stmt)
    return res.scalar_one_or_none() is not None

@router.message(F.chat.type.in_({"group", "supergroup"}))
async def handle_group_messages(message: types.Message, session: AsyncSession):
    logger.info(f"handle_group_messages TRACE: {message.text}")
    user_id = message.from_user.id
    chat_id = message.chat.id
    
    _is_employee = await is_employee(user_id, session)

    if _is_employee:
        # It's an employee replying or posting, reset the timer for this group
        reset_driver_timer(chat_id)
    else:
        # It's a non-employee (assumed Driver). Start or reset the 5-min timer.
        text_lower = message.text.lower() if message.text else ""
        is_call_request = any(kw in text_lower for kw in CALL_KEYWORDS)
        
        start_driver_timer(chat_id, message.message_id, is_call=is_call_request)

