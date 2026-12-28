import asyncio
import importlib.util
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch


SOURCE = Path(__file__).resolve().parents[1] / "main" / "main.py"


class SimulatedPowerLoss(BaseException):
    pass


class ShopTests(unittest.IsolatedAsyncioTestCase):
    async def open_catalog_action(self, data):
        self.update.callback_query = SimpleNamespace(
            from_user=self.update.effective_user, data=data, answer=AsyncMock())
        self.shop.show.reset_mock()
        await self.shop.on_cb(self.update, self.ctx)
        self.shop.show.assert_awaited_once()
        text, rows = self.shop.show.await_args.args[2:4]
        buttons = {button.callback_data: button.text for row in rows for button in row}
        self.assertTrue(all(0 < len(key.encode()) <= 64 for key in buttons))
        return text, buttons

    async def test_saved_list_is_paginated_and_private(self):
        shop = self.shop
        shop.db.executemany("INSERT INTO products(id,section_id,name,price) VALUES(?,1,?,1)",
                            [(n, f"Набор {n}") for n in range(2, 60)])
        shop.db.executemany("INSERT INTO favorites VALUES(1,?)", [(n,) for n in range(1, 58)])
        shop.db.execute("INSERT INTO favorites VALUES(2,58)")
        shop.db.execute("UPDATE products SET delivery_type='old' WHERE id=2")
        text, buttons = await self.open_catalog_action("ext:favorites")
        self.assertIn("1 / 56", text)
        self.assertIn("1 / 7", text)
        self.assertIn("browse:saved:0:1", buttons)
        self.assertNotIn("prod:58", buttons)
        _, buttons = await self.open_catalog_action("browse:saved:0:99")
        self.assertIn("prod:1", buttons)
        _, buttons = await self.open_catalog_action("prod:1")
        self.assertIn("browse:saved:0:6", buttons)
        self.assertIn("ext:favorite:1:0", buttons)
        await self.open_catalog_action("ext:favorite:1:0")
        await self.open_catalog_action("ext:favorite:1:0")
        self.assertIsNone(shop.one("SELECT 1 FROM favorites WHERE user_id=1 AND product_id=1"))
        self.assertTrue(shop.one("SELECT 1 FROM favorites WHERE user_id=2 AND product_id=58"))

    async def test_save_and_alert_buttons_are_idempotent_and_support_old_menus(self):
        shop = self.shop
        shop.db.execute("INSERT INTO products(id,section_id,name,price) VALUES(2,1,'<А & Б>',17)")
        for _ in range(2):
            text, buttons = await self.open_catalog_action("nf:2:1")
            self.assertIn("&lt;А &amp; Б&gt;", text)
            self.assertIn("nf:2:0", buttons)
            _, buttons = await self.open_catalog_action("ext:favorite:2:1")
            self.assertIn("ext:favorite:2:0", buttons)
        _, buttons = await self.open_catalog_action("browse:alerts:0:0")
        self.assertIn("prod:2", buttons)
        _, buttons = await self.open_catalog_action("prod:2")
        self.assertIn("browse:alerts:0:0", buttons)
        await self.open_catalog_action("nf:2")
        await self.open_catalog_action("ext:favorite:2")
        self.assertFalse(shop.q("SELECT * FROM restock_subs"))
        self.assertFalse(shop.q("SELECT * FROM favorites"))
        await self.open_catalog_action("nf:1:1")
        self.assertFalse(shop.q("SELECT * FROM restock_subs"))
        self.assertFalse(shop.q("SELECT * FROM payments"))
        self.assertEqual(shop.balance(1), 40)
        self.assertEqual(shop.stock(1), 3)
        shop.platega_post.assert_not_awaited()
        shop.platega_get.assert_not_awaited()

    async def test_sorting_in_search_preserves_filter_price_and_return_path(self):
        shop = self.shop
        shop.db.execute("UPDATE products SET name='Пакет Ф' WHERE id=1")
        shop.db.executemany("INSERT INTO products(id,section_id,name,price,price_rub) VALUES(?,1,?,?,?)",
                            [(2, "Пакет А", 50, 0), (3, "Пакет Б", 10, 300), (4, "Другое", 1, 1)])
        shop.db.execute("INSERT INTO keys(product_id,value) VALUES(2,'STOCK')")
        self.ctx.user_data["catalog_query"] = "пакет"
        _, buttons = await self.open_catalog_action("browse:find:0:asc:0")
        self.assertEqual([k for k in buttons if k.startswith("prod:")], ["prod:2","prod:1","prod:3"])
        self.assertIn("85 ₽", buttons["prod:2"])
        self.assertIn("browse:find:1:asc:0", buttons)
        _, buttons = await self.open_catalog_action("browse:find:1:desc:0")
        self.assertEqual([k for k in buttons if k.startswith("prod:")], ["prod:1","prod:2"])
        _, buttons = await self.open_catalog_action("prod:2")
        self.assertIn("browse:find:1:desc:0", buttons)
        _, buttons = await self.open_catalog_action("browse:find:0:name:0")
        self.assertEqual([k for k in buttons if k.startswith("prod:")], ["prod:2","prod:3","prod:1"])
        self.assertIn("browse:find:0:0", buttons)
        _, buttons = await self.open_catalog_action("browse:find:0:0")
        self.assertEqual([k for k in buttons if k.startswith("prod:")], ["prod:3","prod:2","prod:1"])

    async def test_availability_counts_products_not_keys_and_handles_empty_english_screens(self):
        shop = self.shop
        shop.LANG[1] = "en"
        shop.db.execute("INSERT INTO sections(id,name) VALUES(2,'empty')")
        shop.db.execute("INSERT INTO products(id,section_id,name,delivery_type) VALUES(2,1,'file','file')")
        shop.db.executemany("INSERT INTO keys(product_id,value,kind,bad) VALUES(2,?,?,?)",
                            [("text","text",0),("bad","file:1",1)])
        _, buttons = await self.open_catalog_action("cat")
        self.assertIn("1/2", buttons["sec:1"])
        self.assertIn("0/0", buttons["sec:2"])
        self.assertIn("Restock alerts", buttons["browse:alerts:0:0"])
        text, _ = await self.open_catalog_action("ext:favorites")
        self.assertIn("Add items", text)
        shop.db.execute("INSERT INTO favorites VALUES(1,2)")
        text, buttons = await self.open_catalog_action("browse:saved:1:0")
        self.assertIn("No items in stock", text)
        self.assertIn("Show all", buttons["browse:saved:0:0"])
        shop.db.execute("INSERT INTO keys(product_id,value,kind) VALUES(2,'asset','file:2')")
        _, buttons = await self.open_catalog_action("cat")
        self.assertIn("2/2", buttons["sec:1"])

    async def test_catalog_search_unicode_and_literal_symbols(self):
        shop = self.shop
        shop.db.execute("UPDATE products SET name='Ключ 100%_A' WHERE id=1")
        shop.db.executemany("INSERT INTO products(section_id,name,price) VALUES(1,?,1)",
                            [(f"КЛЮЧ {n}",) for n in range(19)])
        self.assertEqual(len(shop.browse_products(query="ключ")), 20)
        self.assertEqual(len(shop.browse_products(query="%_")), 1)
        self.assertEqual(len(shop.browse_products(1, available=True)), 1)
        self.ctx.user_data["catalog_query"] = "ключ"
        await shop.section(self.update, self.ctx, None, 100)
        self.assertEqual(self.ctx.user_data["catalog_back"][0], "browse:find:0:2")
        self.assertIn("3 / 3", shop.show.await_args.args[2])
        await shop.product(self.update, self.ctx, 1)
        self.assertEqual(shop.show.await_args.args[3][-1][0].callback_data, "browse:find:0:2")

    def test_inventory_matches_real_delivery_type(self):
        shop = self.shop
        shop.db.execute("INSERT INTO products(id,section_id,name,delivery_type) VALUES(2,1,'File','file')")
        shop.db.executemany("INSERT INTO keys(product_id,value,kind,bad) VALUES(?,?,?,?)",
                            [(1,"wrong","file:1",0),(2,"text","text",0),(2,"ok","file:2",0),(2,"bad","file:3",1)])
        self.assertEqual({row["id"]: row["remaining"] for row in shop.browse_products(1)}, {1:3,2:1})

    async def test_long_product_names_keep_price_and_stock(self):
        label = self.shop.product_label("Очень длинное название " * 15, "1299 ₽ (5 шт.)")
        self.assertLessEqual(len(label),60)
        self.assertIn("1299 ₽",label)
        self.assertIn("5 шт.",label)
        self.assertIn("…",label)
        self.assertEqual(self.shop.short_name("  Название\n\tс пробелами\u200b  "),"Название с пробелами")
        self.assertEqual(self.shop.Btn("  Название\nтовара  ",callback_data="prod:1").text,"Название товара")

    async def test_invalid_referral_does_not_block_registration(self):
        for uid, tail in enumerate(("²", "9" * 19, "9" * 60, "103", "1"), start=100):
            user = SimpleNamespace(id=uid, username=None, full_name="Buyer", language_code="ru")
            message = SimpleNamespace(text="/start ref_" + tail, successful_payment=None)
            update = SimpleNamespace(effective_user=user, pre_checkout_query=None, message=message)
            await self.shop.guard(update, self.ctx)
            row = self.shop.one("SELECT ref_by FROM users WHERE id=?", (uid,))
            self.assertEqual(row["ref_by"], 1 if tail == "1" else None)

    def test_owner_ids_never_join_adjacent_numbers(self):
        parse = self.shop.parse_admin_ids
        self.assertEqual(parse(" 12, 34, 56; 12 "), {12, 34, 56})
        self.assertEqual(parse(""), set())
        for value in ("0", "12 34", "²", "-5", "--1", "12,abc", "9223372036854775808"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "ADMIN_IDS"):
                parse(value)

    def load_shop(self):
        spec = importlib.util.spec_from_file_location("shop_under_test", self.source)
        shop = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {}, clear=True):
            spec.loader.exec_module(shop)
        shop.platega_post = AsyncMock(side_effect=AssertionError("Unexpected gateway request"))
        shop.platega_get = AsyncMock(side_effect=AssertionError("Unexpected gateway request"))
        return shop

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        (root / "main").mkdir()
        self.source = root / "main" / "main.py"
        shutil.copyfile(SOURCE, self.source)
        (root / "config.env").write_text("BOT_TOKEN=123456:dummy-test-value\nADMIN_IDS=999\n", encoding="utf-8")
        self.shop = self.load_shop()
        self.addCleanup(lambda: self.shop.db.close())
        self.shop.db.executemany("INSERT INTO users(id,name,balance) VALUES(?,?,?)",
                                 [(1, "buyer", 40), (2, "other", 0)])
        self.shop.db.execute("INSERT INTO sections(id,name) VALUES(1,'test')")
        self.shop.db.execute("INSERT INTO products(id,section_id,name,price,price_rub) VALUES(1,1,'test',100,100)")
        self.shop.db.executemany("INSERT INTO keys(product_id,value) VALUES(1,?)",
                                 [("KEY-A",), ("KEY-B",), ("KEY-C",)])
        self.bot = SimpleNamespace(username="test_bot", send_message=AsyncMock(),
                                   send_document=AsyncMock(), send_invoice=AsyncMock(),
                                   set_my_commands=AsyncMock())
        self.ctx = SimpleNamespace(user_data={"co": {"pid": 1, "promo": None}}, bot=self.bot)
        self.message = SimpleNamespace(text="100", reply_text=AsyncMock(), from_user=SimpleNamespace(id=1))
        self.update = SimpleNamespace(effective_user=SimpleNamespace(id=1, username="buyer"),
                                      callback_query=None, message=self.message,
                                      effective_message=self.message, effective_chat=SimpleNamespace(id=1))
        self.shop.set_cfg("platega_merchant", "test-merchant")
        self.shop.set_cfg("platega_secret", "test-secret")
        self.shop.set_cfg("platega_methods", "2")
        self.shop.show = AsyncMock()
        self.shop.send = AsyncMock()
        self.shop.notify = AsyncMock()
        self.shop.deliver_order = AsyncMock()

    def promo(self, max_uses=1):
        self.shop.db.execute("INSERT INTO promos(id,code,kind,value,max_uses) VALUES(1,'ONCE','p',50,?)", (max_uses,))
        self.ctx.user_data["co"]["promo"] = 1

    async def create(self, tid="payment-1"):
        self.shop.platega_post = AsyncMock(return_value={"transactionId": tid, "redirect": "https://example.invalid/pay"})
        await self.shop.create_platega_order(self.update, self.ctx)

    async def confirm(self, tid="payment-1"):
        self.shop.platega_get = AsyncMock(return_value={"status": "CONFIRMED"})
        return await self.shop.check_payment(self.ctx, tid)

    def test_root_config_and_environment_override(self):
        self.assertEqual(self.shop.BOT_TOKEN, "123456:dummy-test-value")
        self.assertEqual(self.shop.ADMIN_IDS, {999})
        with patch.dict(os.environ, {"BOT_TOKEN": "environment-token", "ADMIN_IDS": "123"}, clear=True):
            self.shop._load_env()
            self.assertEqual(os.environ["BOT_TOKEN"], "environment-token")
            self.assertEqual(os.environ["ADMIN_IDS"], "123")

    def test_local_config_stays_compatible(self):
        (self.source.parent / "config.env").write_text("BOT_TOKEN=local-token\nADMIN_IDS=456\n", encoding="utf-8")
        with patch.dict(os.environ, {}, clear=True):
            self.shop._load_env()
            self.assertEqual(os.environ["BOT_TOKEN"], "local-token")
            self.assertEqual(os.environ["ADMIN_IDS"], "456")

    def test_missing_config_exits_with_an_error(self):
        for variable in ("BOT_TOKEN", "ADMIN_IDS"):
            with self.subTest(variable=variable), patch.object(self.shop, variable, None):
                with self.assertRaisesRegex(SystemExit, "BOT_TOKEN и ADMIN_IDS"):
                    self.shop.main()

    async def test_support_uses_only_the_configured_contact(self):
        await self.shop.support(self.update, self.ctx)
        _, _, message, rows = self.shop.show.await_args.args
        self.assertIn("пока не указал контакт", message)
        self.assertTrue(all(button.url is None for row in rows for button in row))

        self.shop.set_cfg("support_username", "https://t.me/shop_support")
        await self.shop.support(self.update, self.ctx)
        _, _, message, rows = self.shop.show.await_args.args
        self.assertIn("@shop_support", message)
        self.assertEqual(rows[0][0].url, "https://t.me/shop_support")

    def test_snapshot_preserves_manual_files_and_previous_copy_on_failure(self):
        path = self.shop.create_backup(force=True)
        manual = path.with_name('shop-manual.db')
        manual.write_bytes(b'private')
        for n in range(1,10):
            path.with_name(f'shop-2020-01-{n:02}.db').touch()
        self.shop.create_backup(force=True)
        self.assertTrue(manual.exists())
        self.assertEqual(len(list(path.parent.glob('shop-*.db'))),8)
        before = path.read_bytes()
        with patch.object(self.shop.os,'replace',side_effect=OSError('full')):
            with self.assertRaises(OSError):
                self.shop.create_backup(force=True)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(any(f.is_dir() for f in path.parent.iterdir()))

    def test_batch_counts_match_single_product_stock(self):
        shop = self.shop
        shop.db.execute("INSERT INTO products(id,section_id,name,delivery_type) VALUES(2,1,'File','file'),(3,1,'Empty','key')")
        shop.db.executemany("INSERT INTO keys(product_id,value,kind,sold_to,bad) VALUES(?,?,?,?,?)", [
            (1,'Extra',None,None,0), (1,'Skip','file:q',None,0),
            (2,'File','file:f',None,0), (2,'Sold','file:b',1,0), (2,'Bad','file:c',None,1)])
        counts = {p['id']: p['available'] for p in shop.stock_alert_rows()}
        self.assertEqual(counts, {pid: shop.stock(pid) for pid in (1,2,3)})
        self.assertEqual(counts, {1:4,2:1,3:0})

    async def test_stock_alert_independent_of_backup(self):
        self.shop.db.execute("UPDATE products SET low_threshold=10 WHERE id=1")
        with patch.object(self.shop,'create_backup_threadsafe',side_effect=OSError('full')), patch.object(self.shop,'notify',AsyncMock()) as notify:
            await self.shop.extension_tick(SimpleNamespace())
            notify.assert_awaited_once()

    def test_external_data_directory_and_backup(self):
        data = Path(self.temp.name) / "private-data"
        spec = importlib.util.spec_from_file_location("external_shop", self.source)
        external = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"SELLBOT_DATA_DIR": str(data)}, clear=True):
            spec.loader.exec_module(external)
        try:
            self.assertEqual(Path(external.DB_FILE), data / "shop.db")
            self.assertTrue((data / "shop.db").exists())
            self.assertEqual(external.create_backup(force=True).parent, data / "backups")
        finally:
            external.db.close()

    def test_telegram_token_redacted_from_log_messages_and_exceptions(self):
        import logging
        token = self.shop.BOT_TOKEN
        record = logging.LogRecord("httpx", logging.ERROR, __file__, 1,
                                   "POST https://api.telegram.org/bot%s/getMe", (token,), None)
        self.shop.SecretFilter().filter(record)
        self.assertNotIn(token, record.getMessage())
        self.assertIn("[BOT_TOKEN]", record.getMessage())
        try:
            raise RuntimeError("request failed: " + token)
        except RuntimeError:
            import sys
            record = logging.LogRecord("shop", logging.ERROR, __file__, 1, "error", (), sys.exc_info())
        self.shop.SecretFilter().filter(record)
        self.assertNotIn(token, record.exc_text)

    async def test_reserve_and_payment_are_durable_before_gateway_call(self):
        async def gateway(body):
            row = self.shop.one("SELECT * FROM payments WHERE status='creating'")
            self.assertIsNotNone(row)
            self.assertEqual(row["bal_used"], 40)
            self.assertEqual(self.shop.balance(1), 0)
            self.assertFalse(self.shop.db.in_transaction)
            return {"transactionId": "payment-1", "redirect": "https://example.invalid/pay"}
        self.shop.platega_post = AsyncMock(side_effect=gateway)
        await self.shop.create_platega_order(self.update, self.ctx)
        row = self.shop.one("SELECT * FROM payments")
        self.assertEqual((row["id"], row["status"], row["reserved"]), ("payment-1", "pending", 1))

    async def test_cancel_returns_reserve_once(self):
        self.shop.platega_post = AsyncMock(side_effect=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await self.shop.create_platega_order(self.update, self.ctx)
        self.assertEqual(self.shop.balance(1), 40)
        row = self.shop.one("SELECT * FROM payments")
        self.assertEqual((row["status"], row["reserved"]), ("canceled", 0))
        self.shop.release_pending(row["id"], "canceled")
        self.assertEqual(self.shop.balance(1), 40)

    async def test_restart_recovers_interrupted_creation_once(self):
        self.shop.platega_post = AsyncMock(side_effect=SimulatedPowerLoss)
        with self.assertRaises(SimulatedPowerLoss):
            await self.shop.create_platega_order(self.update, self.ctx)
        self.assertEqual(self.shop.balance(1), 0)
        self.shop.db.close()
        self.shop = self.load_shop()
        self.shop.recover_stuck(startup=True)
        self.shop.recover_stuck(startup=True)
        self.assertEqual(self.shop.balance(1), 40)
        self.assertEqual(self.shop.one("SELECT status FROM payments")["status"], "canceled")

    async def test_gateway_error_returns_reserve(self):
        self.shop.platega_post = AsyncMock(side_effect=RuntimeError("gateway unavailable"))
        await self.shop.create_platega_order(self.update, self.ctx)
        self.assertEqual(self.shop.balance(1), 40)
        self.message.reply_text.assert_awaited_once()
        self.assertEqual(self.shop.one("SELECT status FROM payments")["status"], "canceled")

    async def test_incomplete_gateway_response_returns_reserve(self):
        self.shop.platega_post = AsyncMock(return_value={"transactionId": "incomplete"})
        await self.shop.create_platega_order(self.update, self.ctx)
        self.assertEqual(self.shop.balance(1), 40)
        self.assertEqual(self.shop.one("SELECT status FROM payments")["status"], "canceled")

    async def test_startup_hook_recovers_before_polling(self):
        self.shop.platega_post = AsyncMock(side_effect=SimulatedPowerLoss)
        with self.assertRaises(SimulatedPowerLoss):
            await self.shop.create_platega_order(self.update, self.ctx)
        app = SimpleNamespace(bot=self.bot, bot_data={})
        with patch.object(self.shop, "bg_loop", AsyncMock()), patch.object(self.shop, "extension_loop", AsyncMock()):
            await self.shop.post_init(app)
            await asyncio.gather(*app.bot_data.values())
        self.assertEqual(self.shop.balance(1), 40)

    async def test_menu_timeout_keeps_background_tasks(self):
        app = SimpleNamespace(bot=self.bot, bot_data={})
        self.bot.set_my_commands.side_effect = self.shop.TelegramError("timeout")
        with patch.object(self.shop, "bg_loop", AsyncMock()), patch.object(self.shop, "extension_loop", AsyncMock()):
            await self.shop.post_init(app)
            self.assertEqual(set(app.bot_data), {"bg_task","shop_task"})
            await asyncio.gather(*app.bot_data.values())

    async def test_database_failure_rolls_back_debit(self):
        self.shop.db.execute("CREATE TRIGGER fail_payment BEFORE INSERT ON payments BEGIN SELECT RAISE(ABORT,'test failure'); END")
        await self.shop.create_platega_order(self.update, self.ctx)
        self.assertEqual(self.shop.balance(1), 40)
        self.assertEqual(self.shop.one("SELECT COUNT(*) n FROM payments")["n"], 0)
        self.shop.platega_post.assert_not_awaited()

    async def test_stale_creation_recovers_without_releasing_active_request(self):
        self.shop.platega_post = AsyncMock(side_effect=SimulatedPowerLoss)
        with self.assertRaises(SimulatedPowerLoss):
            await self.shop.create_platega_order(self.update, self.ctx)
        self.shop.recover_stuck()
        self.assertEqual(self.shop.balance(1), 0)
        self.shop.db.execute("UPDATE payments SET upd=?", (self.shop.now() - self.shop.STUCK_AFTER - 1,))
        self.shop.recover_stuck()
        self.assertEqual(self.shop.balance(1), 40)

    async def test_text_topup_without_gateway_reports_error(self):
        self.shop.set_cfg("platega_merchant", "")
        self.ctx.user_data = {"state": "balance_topup_amount"}
        await self.shop.on_text(self.update, self.ctx)
        self.message.reply_text.assert_awaited_once()
        self.bot.send_invoice.assert_not_awaited()

    async def test_text_topup_when_stars_disabled_reports_error(self):
        self.shop.set_cfg("stars_enabled", "0")
        self.ctx.user_data = {"state": "balance_topup_stars_amount"}
        self.message.text = "10"
        await self.shop.on_text(self.update, self.ctx)
        self.message.reply_text.assert_awaited_once()
        self.bot.send_invoice.assert_not_awaited()

    async def test_callback_alert_keeps_popup(self):
        self.update.callback_query = SimpleNamespace(answer=AsyncMock())
        await self.shop.alert(self.update, "test")
        self.update.callback_query.answer.assert_awaited_once_with("test", show_alert=True)
        self.message.reply_text.assert_not_awaited()

    async def test_single_use_promo_cannot_create_two_invoices(self):
        self.promo()
        await self.create()
        await self.create("payment-2")
        self.shop.platega_post.assert_not_awaited()
        self.assertEqual(self.shop.one("SELECT COUNT(*) n FROM payments")["n"], 1)
        self.assertEqual(await self.confirm(), "done")
        self.assertEqual(self.shop.one("SELECT used FROM promos")["used"], 1)
        self.assertEqual(self.shop.stock(1), 2)

    async def test_single_use_promo_reserves_global_limit(self):
        self.promo()
        await self.create()
        self.update.effective_user.id = 2
        await self.create("payment-2")
        self.shop.platega_post.assert_not_awaited()
        self.assertEqual(self.shop.one("SELECT COUNT(*) n FROM payments")["n"], 1)

    async def test_canceled_invoice_releases_promo_and_balance(self):
        self.promo()
        await self.create()
        self.shop.release_pending("payment-1", "canceled")
        self.assertEqual(self.shop.balance(1), 40)
        await self.create("payment-2")
        self.shop.platega_post.assert_awaited_once()
        self.assertEqual(await self.confirm("payment-2"), "done")

    async def test_inflight_promo_cannot_also_be_used_with_balance(self):
        self.promo(max_uses=5)
        await self.create()
        self.shop.balance_change("test", "UPDATE users SET balance=100 WHERE id=1", ())
        order = self.shop.fulfill(1, 1, 1, 1, 50, 50, 0, 50, "balance", "")
        self.assertIsNone(order)
        self.assertEqual(self.shop.balance(1), 100)

    async def test_legacy_invoice_over_promo_limit_credits_money(self):
        self.promo()
        self.shop.db.execute("UPDATE promos SET used=1")
        self.shop.db.execute("INSERT INTO payments(id,payer,owner,pid,promo_id,bal_used,final,rub,method,ts) "
                             "VALUES('legacy',1,1,1,1,0,50,50,2,?)", (self.shop.now(),))
        self.assertEqual(await self.confirm("legacy"), "nostock")
        self.assertEqual(self.shop.balance(1), 90)
        self.assertEqual(self.shop.stock(1), 3)

    async def test_confirmed_payment_and_fulfillment_are_idempotent(self):
        await self.create()
        self.assertEqual(await self.confirm(), "done")
        self.assertEqual(await self.confirm(), "done")
        existing = self.shop.fulfill(1, 1, 1, 0, 40, 60, 0, 60, "platega", "payment-1", prepaid=True)
        self.assertIsNotNone(existing)
        self.assertEqual(self.shop.one("SELECT COUNT(*) n FROM orders")["n"], 1)
        self.assertEqual(self.shop.stock(1), 2)

    async def test_out_of_stock_returns_gateway_amount_and_reserved_balance_once(self):
        await self.create()
        self.shop.db.execute("DELETE FROM keys")
        self.assertEqual(await self.confirm(), "nostock")
        self.assertEqual(self.shop.balance(1), 100)
        self.assertEqual(await self.confirm(), "nostock")
        self.assertEqual(self.shop.balance(1), 100)

    async def test_late_payment_after_expiry_credits_only_external_amount_once(self):
        self.promo()
        await self.create()
        self.shop.release_pending("payment-1", "expired")
        self.assertEqual(self.shop.balance(1), 40)
        self.assertEqual(await self.confirm(), "late")
        self.assertEqual(self.shop.balance(1), 50)
        self.assertEqual(await self.confirm(), "late")
        self.assertEqual(self.shop.balance(1), 50)
        self.assertEqual(self.shop.one("SELECT COUNT(*) n FROM orders")["n"], 0)

    async def test_stars_topup_redelivery_credits_once(self):
        self.message.successful_payment = SimpleNamespace(invoice_payload="bt:1:10",
            telegram_payment_charge_id="test-stars-charge", total_amount=10)
        await self.shop.paid(self.update, self.ctx)
        await self.shop.paid(self.update, self.ctx)
        self.assertEqual(self.shop.balance(1), 57)
        self.assertEqual(self.shop.one("SELECT COUNT(*) n FROM topups")["n"], 1)


if __name__ == "__main__":
    unittest.main()
