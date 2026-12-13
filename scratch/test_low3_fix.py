import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath("backend"))

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
from app.services.fee_head_service import FeeHeadService
from app.models.fee_head import FeeHead

async def test_fee_head_delete():
    tenant_id = "school_123"
    head_id = "head_456"

    # Test 1: Locked structure blocks deletion
    session = AsyncMock()
    mock_head = FeeHead(id=head_id, tenant_id=tenant_id, name="Tuition Fee", code="TUIT")
    # First query for fee_head
    # Second query for locked structure
    def execute_side_effect(stmt, *args, **kwargs):
        res = MagicMock()
        # string representation of statement
        stmt_str = str(stmt)
        if "FROM fee_heads" in stmt_str:
            res.scalars.return_value.first.return_value = mock_head
        elif "is_locked" in stmt_str or "fee_structures" in stmt_str:
            res.scalars.return_value.first.return_value = "Grade 10 General"
        else:
            res.scalars.return_value.first.return_value = None
        return res

    session.execute.side_effect = execute_side_effect
    session.scalar.return_value = 0

    try:
        await FeeHeadService.delete_fee_head(session, tenant_id, head_id)
        assert False, "Should have raised HTTPException for locked structure"
    except HTTPException as e:
        assert e.status_code == 400
        assert "locked fee structure" in e.detail
        print("[PASS] Test 1: Locked structure blocks delete")

    # Test 2: Assigned students block deletion
    def execute_side_effect_2(stmt, *args, **kwargs):
        res = MagicMock()
        stmt_str = str(stmt)
        if "FROM fee_heads" in stmt_str:
            res.scalars.return_value.first.return_value = mock_head
        elif "is_locked" in stmt_str:
            res.scalars.return_value.first.return_value = None
        return res

    session.execute.side_effect = execute_side_effect_2
    session.scalar.return_value = 5  # 5 assigned students

    try:
        await FeeHeadService.delete_fee_head(session, tenant_id, head_id)
        assert False, "Should have raised HTTPException for assigned students"
    except HTTPException as e:
        assert e.status_code == 400
        assert "5 student(s)" in e.detail
        print("[PASS] Test 2: Assigned students block delete")

    # Test 3: Unlocked, unassigned fee head deletes successfully
    session.scalar.return_value = 0
    added_items = []
    session.add = lambda x: added_items.append(x)
    deleted_items = []
    session.delete = AsyncMock(side_effect=lambda x: deleted_items.append(x))

    result = await FeeHeadService.delete_fee_head(session, tenant_id, head_id, actor_user_id="user_admin")
    assert result is True
    assert mock_head in deleted_items
    assert len(added_items) == 1
    audit = added_items[0]
    assert audit.action == "DELETE_FEE_HEAD"
    assert audit.school_id == tenant_id
    print("[PASS] Test 3: Clean deletion succeeds with tenant audit")

if __name__ == "__main__":
    asyncio.run(test_fee_head_delete())
