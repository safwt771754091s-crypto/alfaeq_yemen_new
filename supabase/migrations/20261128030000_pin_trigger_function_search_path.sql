-- Pin search_path for simple timestamp trigger functions.
alter function private.moment_touch_updated_at() set search_path = pg_catalog;
alter function private.reel_touch_updated_at() set search_path = pg_catalog;
alter function private.live_room_touch_updated_at() set search_path = pg_catalog;
