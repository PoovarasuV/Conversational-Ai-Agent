import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from app.db import Database
from app.actions import ActionService
from app.memory import MemoryService
from app.llm import ModelRouter


def make_db(tmp_path): return Database(str(tmp_path / "test.db"))

def test_latest_reminder_revision_wins(tmp_path):
    db=make_db(tmp_path); actions=ActionService(db); cid='c1'; uid='u1'
    v1=db.begin_instruction(cid,uid,'Remind me to call Rahul at 6 PM.')
    first=actions.process_instruction(cid,v1,'Remind me to call Rahul at 6 PM.')
    assert first and first['status']=='scheduled'
    v2=db.begin_instruction(cid,uid,'Actually, make that 7 PM.')
    second=actions.process_instruction(cid,v2,'Actually, make that 7 PM.')
    rows=db.actions(cid)
    assert second and second['revision']==2
    assert sorted(x['status'] for x in rows)==['cancelled','scheduled']
    assert second['due_at'].split('T')[1].startswith('19:00')

def test_stale_instruction_cannot_create_action(tmp_path):
    db=make_db(tmp_path); actions=ActionService(db); cid='c2'
    old=db.begin_instruction(cid,'u','Remind me to call Rahul at 6 PM.')
    new=db.begin_instruction(cid,'u','Actually, make that 7 PM.')
    assert actions.process_instruction(cid,old,'Remind me to call Rahul at 6 PM.') is None
    assert db.actions(cid)==[]
    corrected=actions.process_instruction(cid,new,'Actually, make that 7 PM.')
    assert corrected and corrected['description']=='call Rahul'
    assert corrected['due_at'].split('T')[1].startswith('19:00')

def test_action_fires_once(tmp_path):
    db=make_db(tmp_path); actions=ActionService(db); cid='c3'
    v=db.begin_instruction(cid,'u','Remind me to submit the report at 6 PM.')
    item=actions.process_instruction(cid,v,'Remind me to submit the report at 6 PM.')
    with db.transaction() as c:
        c.execute("UPDATE actions SET due_at=? WHERE id=?", ((datetime.now(ZoneInfo('Asia/Kolkata'))-timedelta(minutes=1)).isoformat(),item['id']))
    first=actions.tick(); second=actions.tick()
    assert len(first)==1 and len(second)==0
    assert db.actions(cid)[0]['status']=='triggered'

def test_assistant_commit_rejects_old_version(tmp_path):
    db=make_db(tmp_path); cid='c4'
    v1=db.begin_instruction(cid,'u','first'); v2=db.begin_instruction(cid,'u','second')
    assert not db.save_assistant_if_current(cid,v1,'stale answer','local')
    assert db.save_assistant_if_current(cid,v2,'current answer','local')
    assert [m['content'] for m in db.messages(cid) if m['role']=='assistant']==['current answer']

@pytest.mark.asyncio
async def test_memory_correction_overwrites_preference(tmp_path):
    db=make_db(tmp_path); memory=MemoryService(db)
    async def no_embed(text): return None
    memory.embed=no_embed
    await memory.capture_explicit('u','I prefer Python.')
    await memory.capture_explicit('u','Actually, I prefer Java.')
    rows=db.memories('u')
    assert len(rows)==1 and rows[0]['value']=='Java'
    results=await memory.retrieve('u','Which programming language do I prefer?')
    assert results and results[0]['value']=='Java'

def test_router_privacy_and_complexity():
    from app.config import settings
    router=ModelRouter(); original=settings.gemini_api_key
    object.__setattr__(settings,'gemini_api_key','')
    try:
        assert router.choose('Keep this local and private: summarize my notes.',False)=='local'
        assert router.choose('Please analyze this architecture and compare the trade-offs.')=='local'
    finally:
        object.__setattr__(settings,'gemini_api_key',original)

def test_simultaneous_instruction_versions_are_serialized(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    db=make_db(tmp_path); cid='parallel'; uid='u'
    def submit(i): return db.begin_instruction(cid,uid,f'instruction {i}')
    with ThreadPoolExecutor(max_workers=8) as pool:
        versions=list(pool.map(submit,range(12)))
    assert sorted(versions)==list(range(1,13))
    assert db.current_version(cid)==12
    assert not db.save_assistant_if_current(cid,11,'late response','local')
    assert db.save_assistant_if_current(cid,12,'latest response','local')

@pytest.mark.asyncio
async def test_provider_network_failure_falls_back_before_first_token():
    from app.config import settings
    router=ModelRouter(); original=settings.gemini_api_key
    object.__setattr__(settings,'gemini_api_key','test-key')
    router.choose=lambda prompt, privacy=False: 'local'
    async def fail_before():
        if False: yield ''
        raise OSError('local connection lost')
    async def cloud_ok(messages):
        yield 'cloud response'
    router._ollama=lambda messages: fail_before()
    router._gemini=cloud_ok
    try:
        chunks=[chunk async for chunk,provider in router.stream([{'role':'user','content':'hello'}],'hello')]
        assert chunks==['cloud response']
        assert router.last_route=='cloud'
    finally:
        object.__setattr__(settings,'gemini_api_key',original)

@pytest.mark.asyncio
async def test_provider_failure_after_partial_token_is_not_replayed():
    from app.config import settings
    router=ModelRouter(); original=settings.gemini_api_key
    object.__setattr__(settings,'gemini_api_key','test-key')
    router.choose=lambda prompt, privacy=False: 'local'
    async def fail_after():
        yield 'partial'
        raise OSError('connection lost mid-stream')
    async def cloud_should_not_run(messages):
        yield 'duplicate answer'
    router._ollama=lambda messages: fail_after()
    router._gemini=cloud_should_not_run
    try:
        received=[]
        with pytest.raises(RuntimeError,match='after streaming began'):
            async for chunk,provider in router.stream([{'role':'user','content':'hello'}],'hello'):
                received.append(chunk)
        assert received==['partial']
    finally:
        object.__setattr__(settings,'gemini_api_key',original)

@pytest.mark.asyncio
async def test_temporary_instruction_is_not_persisted(tmp_path):
    db=make_db(tmp_path); memory=MemoryService(db)
    async def no_embed(text): return None
    memory.embed=no_embed
    captured=await memory.capture_explicit('u','For this answer only, use bullet points.')
    assert captured is None
    assert db.memories('u')==[]
