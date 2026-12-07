import asyncio
import tempfile
import unittest
from pathlib import Path

import aiosqlite

from bot.community.signups import SCHEMA, Signups


class SignupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "activity.db"
        self.a = await self.open_store()
        self.b = await self.open_store()
        self.event = (await self.a.create(10,20,30,"Ивент",1)).event_id

    async def open_store(self):
        conn = await aiosqlite.connect(self.path)
        self.addAsyncCleanup(conn.close)
        await conn.executescript(SCHEMA)
        return Signups(conn,asyncio.Lock())

    async def test_last_seat_independent_connections(self):
        states = await asyncio.gather(*(store.update(10,20,self.event,user,"join")
                                        for store,user in [(self.a,31),(self.b,32)]))
        self.assertEqual(sorted(s.place for s in states),[1,2])
        state = await self.a.update(10,20,self.event,0,"roster")
        first,second = state.users
        await self.a.update(10,20,self.event,first,"leave")
        promoted = await self.b.update(10,20,self.event,second,"status")
        self.assertEqual((promoted.place,promoted.total),(1,1))
        self.assertEqual((await self.a.update(10,20,self.event,first,"join")).place,2)

    async def test_retry_and_reopen_from_disk(self):
        same = await self.b.create(10,20,30,"Ивент",1)
        self.assertEqual(same.event_id,self.event)
        await asyncio.gather(*(s.update(10,20,self.event,31,"join") for s in (self.a,self.b)))
        restarted = await self.open_store()
        state = await restarted.update(10,20,self.event,31,"status")
        self.assertEqual((state.total,state.place),(1,1))
        self.assertEqual(len(await restarted.listing(10,20)),1)

    async def test_scope_and_close(self):
        await self.a.update(10,20,self.event,33,"join")
        for guild,channel in ((10,21),(11,20)):
            for action in ("roster","join","close"):
                with self.assertRaises(ValueError):
                    await self.b.update(guild,channel,self.event,33,action)
            self.assertEqual(await self.a.listing(guild,channel),[])
        closed = await self.a.update(10,20,self.event,0,"close")
        self.assertTrue(closed.closed)
        self.assertEqual(closed.total,0)
        with self.assertRaises(ValueError):
            await self.b.update(10,20,self.event,33,"join")
        self.assertEqual(await self.b.listing(10,20),[])

    async def test_join_racing_close_leaves_no_entries(self):
        await asyncio.gather(self.a.update(10,20,self.event,33,"join"),
                             self.b.update(10,20,self.event,0,"close"),return_exceptions=True)
        state = await self.a.update(10,20,self.event,33,"roster")
        self.assertTrue(state.closed)
        self.assertEqual(state.users,())

    async def test_fifo_after_several_cancellations(self):
        for user in range(10):
            await self.a.update(10,20,self.event,user,"join")
        for user in (0,1,5):
            await self.a.update(10,20,self.event,user,"leave")
        self.assertEqual((await self.a.update(10,20,self.event,2,"status")).place,1)
        self.assertEqual((await self.b.update(10,20,self.event,3,"status")).place,2)

    async def test_invalid_input_and_unknown_event(self):
        for title,capacity in (("  ",2),("x",0),("x",101)):
            with self.assertRaises(ValueError):
                await self.a.create(10,20,44,title,capacity)
        with self.assertRaises(ValueError):
            await self.a.update(10,20,self.event+1,33,"status")

    async def test_checkin_requires_seat_and_survives_restart(self):
        async def change(uid, action):
            return await self.a.update(10,20,self.event,uid,action)

        with self.assertRaises(ValueError):
            await change(50,"checkin")
        for uid in (50,51):
            await change(uid,"join")
        with self.assertRaises(ValueError):
            await change(51,"checkin")
        await asyncio.gather(change(50,"checkin"),self.b.update(10,20,self.event,50,"checkin"))
        restarted = await self.open_store()
        state = await restarted.update(10,20,self.event,0,"roster")
        self.assertEqual(state.ready_users,(50,))
        await change(50,"leave")
        self.assertFalse((await change(51,"status")).checked_in)
        self.assertTrue((await change(51,"checkin")).checked_in)
        await change(50,"join")
        self.assertFalse((await change(50,"status")).checked_in)

    async def test_draw_has_no_reserves_or_duplicate_players(self):
        event = (await self.a.create(10,20,91,"Турнир",7)).event_id
        for uid in range(10,20):
            await self.a.update(10,20,event,uid,"join")
        for uid in range(10,15):
            await self.a.update(10,20,event,uid,"checkin")
        roster = await self.a.update(10,20,event,0,"roster")
        for ready,players in ((True,range(10,15)),(False,range(10,17))):
            teams = roster.teams(3,ready)
            self.assertCountEqual([uid for team in teams for uid in team],players)
            self.assertLessEqual(max(map(len,teams))-min(map(len,teams)),1)
            reopened = await self.b.update(10,20,event,0,"roster")
            self.assertEqual(teams,reopened.teams(3,ready))
        with self.assertRaises(ValueError):
            roster.teams(6)

    async def test_close_clears_checkins_and_guards_scope(self):
        await self.a.update(10,20,self.event,41,"join")
        for guild,channel in ((10,21),(11,20)):
            with self.assertRaises(ValueError):
                await self.b.update(guild,channel,self.event,41,"checkin")
        await self.a.update(10,20,self.event,41,"checkin")
        await self.b.update(10,20,self.event,0,"close")
        closed = await self.a.update(10,20,self.event,41,"roster")
        self.assertFalse(closed.checked_in)
        self.assertEqual(closed.ready_users,())
        with self.assertRaises(ValueError):
            closed.teams(2,False)

    async def test_replies_free_seats_and_keep_order(self):
        for uid in (60, 61):
            await self.a.update(10,20,self.event,uid,"join")
        await self.a.update(10,20,self.event,60,"checkin")
        # Ответ «возможно» освобождает место и снимает отметку.
        state = await self.a.update(10,20,self.event,60,"maybe")
        self.assertEqual((state.place,state.answer,state.checked_in),(None,"maybe",False))
        self.assertEqual((await self.b.update(10,20,self.event,61,"status")).place,1)
        for uid in (62,63):
            await self.a.update(10,20,self.event,uid,"maybe")
        await self.a.update(10,20,self.event,60,"maybe")  # повторный клик порядок не меняет
        await self.a.update(10,20,self.event,62,"no")
        roster = await self.a.update(10,20,self.event,0,"roster")
        self.assertEqual((roster.maybe_users,roster.no_users),((60,63),(62,)))
        # Запись снимает ответ, «Выйти» со старой карточки убирает отовсюду.
        await self.a.update(10,20,self.event,63,"join")
        await self.a.update(10,20,self.event,62,"leave")
        roster = await self.b.update(10,20,self.event,0,"roster")
        self.assertEqual((roster.users,roster.maybe_users,roster.no_users),((61,63),(60,),()))
        self.assertEqual((await self.a.update(10,20,self.event,62,"status")).position(),"Вы не записаны.")

    async def test_edit_validates_and_rejects_closed(self):
        state = await self.a.edit(10,20,self.event,capacity=3,description="  ",duration=90)
        self.assertEqual((state.capacity,state.description,state.duration),(3,None,90))
        for bad in ({"capacity":0},{"duration":0},{"title":" "},{"location":"x"*201},{"color":"red"}):
            with self.assertRaises(ValueError):
                await self.a.edit(10,20,self.event,**bad)
        await self.a.update(10,20,self.event,0,"close")
        with self.assertRaises(ValueError):
            await self.a.edit(10,20,self.event,title="После закрытия")
