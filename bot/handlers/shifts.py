import re
import logging
from datetime import datetime, timezone
from aiogram import Router, F, types
from aiogram.filters import Command
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.models import Employee, Shift, ShiftStatus

router = Router()

# Matches: check in #A001 or /check in #A001
CHECK_IN_PATTERN = re.compile(r"^/?check\s+in\s+(#\w+)", re.IGNORECASE)
CHECK_OUT_PATTERN = re.compile(r"^/?check\s+out\s+(#\w+)", re.IGNORECASE)

@router.message(Command("start"))
async def cmd_start(message: types.Message, **kwargs):
    await message.reply(
        "👋 Welcome! I am the Dispatch Control Bot.\n\n"
        "To start a shift, type:\n`/check in #A001` or `check in #A001`\n\n"
        "To end a shift, type:\n`/check out #A001` or `check out #A001`",
        parse_mode="Markdown"
    )

@router.message(F.text.regexp(CHECK_IN_PATTERN))
async def cmd_check_in(message: types.Message, session: AsyncSession):
    logging.info(f"cmd_check_in TRACE: {message.text}")
    match = CHECK_IN_PATTERN.match(message.text)
    if not match:
        return
    
    emp_code = match.group(1).upper()
    user_id = message.from_user.id
    username = message.from_user.username

    # 1. Ensure employee code is created or fetch the existing one
    stmt = select(Employee).where(Employee.employee_code == emp_code)
    result = await session.execute(stmt)
    employee = result.scalar_one_or_none()

    if not employee:
        # Create new employee mapping if it's their very first check-in
        employee = Employee(
            employee_code=emp_code,
            telegram_id=user_id,
            username=username
        )
        session.add(employee)
        await session.commit()
        await session.refresh(employee)
    else:
        # Update username/ID if they somehow changed
        employee.telegram_id = user_id
        employee.username = username
        await session.commit()

    # 2. Check if already active shift
    stmt_shift = select(Shift).where(Shift.employee_id == employee.id, Shift.status == ShiftStatus.ACTIVE)
    res_shift = await session.execute(stmt_shift)
    active_shift = res_shift.scalar_one_or_none()

    if active_shift:
        await message.reply(f"⚠️ Employee {emp_code} is already checked in.")
        return

    # 3. Create a new active shift
    new_shift = Shift(employee_id=employee.id)
    session.add(new_shift)
    await session.commit()

    await message.reply(f"✅ Shift started for {emp_code}. Good luck!")

@router.message(F.text.regexp(CHECK_OUT_PATTERN))
async def cmd_check_out(message: types.Message, session: AsyncSession):
    match = CHECK_OUT_PATTERN.match(message.text)
    if not match:
        return
    
    emp_code = match.group(1).upper()

    # Get employee
    stmt = select(Employee).where(Employee.employee_code == emp_code)
    result = await session.execute(stmt)
    employee = result.scalar_one_or_none()

    if not employee:
        await message.reply(f"❌ Cannot find employee {emp_code}.")
        return

    # Find active shift
    stmt_shift = select(Shift).where(Shift.employee_id == employee.id, Shift.status == ShiftStatus.ACTIVE)
    res_shift = await session.execute(stmt_shift)
    active_shift = res_shift.scalar_one_or_none()

    if not active_shift:
        await message.reply(f"⚠️ Employee {emp_code} has no active shift to check out from.")
        return

    active_shift.check_out_time = datetime.now(timezone.utc)
    active_shift.status = ShiftStatus.CLOSED
    await session.commit()

    duration = active_shift.check_out_time - active_shift.check_in_time
    hours, remainder = divmod(duration.total_seconds(), 3600)
    minutes, _ = divmod(remainder, 60)

    # Calculate cumulative time for today
    today_start = datetime.combine(datetime.now(timezone.utc).date(), datetime.min.time(), tzinfo=timezone.utc)
    stmt_all_shifts = select(Shift).where(
        Shift.employee_id == employee.id,
        Shift.check_out_time >= today_start
    )
    res_all_shifts = await session.execute(stmt_all_shifts)
    today_shifts = res_all_shifts.scalars().all()
    
    total_seconds = sum((s.check_out_time - s.check_in_time).total_seconds() for s in today_shifts if s.check_out_time)
    t_hours, t_remainder = divmod(total_seconds, 3600)
    t_minutes, _ = divmod(t_remainder, 60)

    await message.reply(
        f"🔴 Shift ended for {emp_code}.\n"
        f"This shift: {int(hours)}h {int(minutes)}m\n"
        f"Total today: {int(t_hours)}h {int(t_minutes)}m"
    )
    logging.info(f"cmd_check_out completed for {emp_code}")

