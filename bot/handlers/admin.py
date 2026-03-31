import re
from datetime import datetime, date, timezone
from uuid import UUID

from aiogram import Router, F, types
from aiogram.filters import Command
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func

from db.models import Employee, Shift, ShiftStatus, Penalty

router = Router()

PENALTY_ADD_PATTERN = re.compile(r"^/penalty\s+(#\w+)\s+(\d+(?:\.\d+)?)\s+(.+)", re.IGNORECASE)
PENALTY_CANCEL_PATTERN = re.compile(r"^/cancel_penalty\s+(.+)", re.IGNORECASE)

@router.message(Command("online"))
async def cmd_online(message: types.Message, session: AsyncSession):
    stmt = select(Employee, Shift).join(Shift).where(Shift.status == ShiftStatus.ACTIVE)
    res = await session.execute(stmt)
    active_shifts = res.all()
    
    if not active_shifts:
        await message.reply("💤 No employees are currently on shift.")
        return

    text = "🟢 **Online Employees:**\n\n"
    for emp, shift in active_shifts:
        duration = datetime.now(timezone.utc) - shift.check_in_time
        hours, remainder = divmod(duration.total_seconds(), 3600)
        minutes, _ = divmod(remainder, 60)
        text += f"- {emp.employee_code} (@{emp.username}): {int(hours)}h {int(minutes)}m\n"
        
    await message.reply(text, parse_mode="Markdown")


@router.message(Command("penalties"))
async def cmd_penalties(message: types.Message, session: AsyncSession):
    # Matches: /penalties today or /penalties #A001
    args = message.text.split()[1:]
    if not args:
        await message.reply("Usage: /penalties today OR /penalties #A001")
        return

    if args[0].lower() == "today":
        today_start = datetime.combine(date.today(), datetime.min.time())
        stmt = select(Penalty, Employee).join(Employee).where(
            Penalty.created_at >= today_start,
            Penalty.is_canceled == False
        )
        res = await session.execute(stmt)
        records = res.all()
        
        if not records:
            await message.reply("Zero penalties today! 🎉")
            return
            
        txt = "📊 **Penalties Today:**\n\n"
        for pen, emp in records:
            txt += f"{emp.employee_code} - ${pen.amount} - {pen.reason} (ID: `{pen.id}`)\n"
        await message.reply(txt, parse_mode="Markdown")
        
    elif args[0].startswith("#"):
        emp_code = args[0].upper()
        # Find ID
        stmt = select(Employee).where(Employee.employee_code == emp_code)
        res = await session.execute(stmt)
        emp = res.scalar_one_or_none()
        if not emp:
            await message.reply("Employee not found.")
            return
            
        stmt = select(Penalty).where(Penalty.employee_id == emp.id, Penalty.is_canceled == False)
        res = await session.execute(stmt)
        records = res.scalars().all()
        
        if not records:
            await message.reply(f"No penalties found for {emp_code}.")
            return
            
        total = sum(p.amount for p in records)
        txt = f"📊 **Penalties for {emp_code}:**\nTotal: ${total}\n\n"
        for p in records:
             txt += f"• ${p.amount} - {p.reason} (ID: `{p.id}`)\n"
        await message.reply(txt, parse_mode="Markdown")


@router.message(F.text.regexp(PENALTY_ADD_PATTERN))
async def add_penalty(message: types.Message, session: AsyncSession):
    match = PENALTY_ADD_PATTERN.match(message.text)
    if not match:
        return
        
    emp_code = match.group(1).upper()
    amount = float(match.group(2))
    reason = match.group(3)
    
    stmt = select(Employee).where(Employee.employee_code == emp_code)
    res = await session.execute(stmt)
    emp = res.scalar_one_or_none()
    
    if not emp:
        await message.reply(f"Employee {emp_code} not found.")
        return
        
    penalty = Penalty(employee_id=emp.id, amount=amount, reason=f"[Manual] {reason}")
    session.add(penalty)
    await session.commit()
    
    await message.reply(f"🚨 Penalty of ${amount} applied to {emp_code}.\nReason: {reason}\nID: `{penalty.id}`", parse_mode="Markdown")

@router.message(F.text.regexp(PENALTY_CANCEL_PATTERN))
async def cancel_penalty(message: types.Message, session: AsyncSession):
    match = PENALTY_CANCEL_PATTERN.match(message.text)
    if not match: return
    
    try:
        p_id = UUID(match.group(1).strip())
    except ValueError:
        await message.reply("Invalid UUID format.")
        return
        
    stmt = select(Penalty).where(Penalty.id == p_id)
    res = await session.execute(stmt)
    penalty = res.scalar_one_or_none()
    
    if not penalty:
        await message.reply("Penalty not found.")
        return
        
    penalty.is_canceled = True
    await session.commit()
    await message.reply(f"✅ Penalty {p_id} has been canceled.")
