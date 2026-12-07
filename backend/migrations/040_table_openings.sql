-- 040: 厅-桌-座复合身份、桌牌与逐桌开席单
--
-- 业务前提：两厅各两张桌，桌号在厅间重复，桌内座号在同厅不同桌之间也重复。
-- 因此座位的唯一身份是 (hall, table_code, seat)，而不是 (hall, seat)。
-- 开席凭据细化到“厅 + 桌”，每张开席单冻结所据座次稿与当时摆位指纹。

-- 1) seat_spots 增加桌维度 -------------------------------------------------
ALTER TABLE seat_spots ADD COLUMN IF NOT EXISTS table_code text;

-- 旧种子数据的座码自带桌前缀（A-01 -> A，B-01 -> B），据此回填。
UPDATE seat_spots
   SET table_code = split_part(seat, '-', 1)
 WHERE table_code IS NULL AND position('-' IN seat) > 0;
UPDATE seat_spots SET table_code = 'T1' WHERE table_code IS NULL;
ALTER TABLE seat_spots ALTER COLUMN table_code SET NOT NULL;
-- 兼容旧式仅写 (hall,seat,table_name) 的录入口径：缺省归入 T1，复合主键仍成立。
ALTER TABLE seat_spots ALTER COLUMN table_code SET DEFAULT 'T1';

-- 2) guest_places 增加桌维度并切换复合外键/唯一约束 -------------------------
ALTER TABLE guest_places ADD COLUMN IF NOT EXISTS table_code text;
UPDATE guest_places gp
   SET table_code = s.table_code
  FROM seat_spots s
 WHERE s.hall = gp.hall AND s.seat = gp.seat AND gp.table_code IS NULL;
UPDATE guest_places SET table_code = 'T1' WHERE table_code IS NULL;
ALTER TABLE guest_places ALTER COLUMN table_code SET NOT NULL;
ALTER TABLE guest_places ALTER COLUMN table_code SET DEFAULT 'T1';

ALTER TABLE guest_places DROP CONSTRAINT IF EXISTS guest_places_hall_seat_fkey;
ALTER TABLE guest_places DROP CONSTRAINT IF EXISTS guest_places_event_edition_hall_seat_key;

-- 3) placard_sightings 增加 observed_table，支持桌牌的桌级定位 ---------------
ALTER TABLE placard_sightings ADD COLUMN IF NOT EXISTS observed_table text;
UPDATE placard_sightings ps
   SET observed_table = s.table_code
  FROM seat_spots s
 WHERE s.hall = ps.observed_hall AND s.seat = ps.observed_seat
   AND ps.observed_table IS NULL;

ALTER TABLE placard_sightings DROP CONSTRAINT IF EXISTS placard_sightings_observed_hall_observed_seat_fkey;
ALTER TABLE placard_sightings DROP CONSTRAINT IF EXISTS placard_sightings_check;

-- 4) 切换 seat_spots 主键为 (hall, table_code, seat) -------------------------
ALTER TABLE seat_spots DROP CONSTRAINT IF EXISTS seat_spots_pkey;
ALTER TABLE seat_spots ADD CONSTRAINT seat_spots_pkey PRIMARY KEY (hall, table_code, seat);

ALTER TABLE guest_places
    ADD CONSTRAINT guest_places_spot_fkey
    FOREIGN KEY (hall, table_code, seat) REFERENCES seat_spots(hall, table_code, seat);
ALTER TABLE guest_places
    ADD CONSTRAINT guest_places_edition_spot_key
    UNIQUE (event, edition, hall, table_code, seat);

ALTER TABLE placard_sightings
    ADD CONSTRAINT placard_sightings_spot_fkey
    FOREIGN KEY (observed_hall, observed_table, observed_seat)
    REFERENCES seat_spots(hall, table_code, seat);
-- 三种记录形态：全部为空（入库存放）；或厅+桌齐备（桌级/座级观察，座号可空）。
ALTER TABLE placard_sightings
    ADD CONSTRAINT placard_sightings_location_check CHECK (
        (observed_hall IS NULL AND observed_table IS NULL AND observed_seat IS NULL)
        OR (observed_hall IS NOT NULL AND observed_table IS NOT NULL)
    );

-- 5) physical_placards 区分桌牌与客人宴牌 -----------------------------------
ALTER TABLE physical_placards
    ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'guest'
    CHECK (kind IN ('guest', 'table'));
ALTER TABLE physical_placards ADD COLUMN IF NOT EXISTS home_hall text;
ALTER TABLE physical_placards ADD COLUMN IF NOT EXISTS home_table text;
-- 桌牌不绑定 guest_code；Postgres 唯一约束中多个 NULL 互不冲突。
ALTER TABLE physical_placards ALTER COLUMN guest_code DROP NOT NULL;
ALTER TABLE physical_placards
    ADD CONSTRAINT physical_placards_home_hall_fkey
    FOREIGN KEY (home_hall) REFERENCES dining_halls(code);
ALTER TABLE physical_placards
    ADD CONSTRAINT physical_placards_kind_fields_check CHECK (
        (kind = 'guest' AND guest_code IS NOT NULL)
        OR (kind = 'table' AND home_hall IS NOT NULL AND home_table IS NOT NULL)
    );
-- 每张桌至多一块本桌桌牌。
CREATE UNIQUE INDEX IF NOT EXISTS physical_table_placard_home_ux
    ON physical_placards(event, home_hall, home_table) WHERE kind = 'table';

-- 6) 逐桌开席单（开席凭据）--------------------------------------------------
CREATE TABLE IF NOT EXISTS table_openings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event text NOT NULL REFERENCES banquet_events(code),
    hall text NOT NULL REFERENCES dining_halls(code),
    table_code text NOT NULL,
    order_ref text NOT NULL UNIQUE,
    edition integer NOT NULL,
    source_ref text NOT NULL,
    roster_sha256 text NOT NULL,
    placement_sha256 text NOT NULL,
    placement_watermark bigint NOT NULL,
    snapshot jsonb NOT NULL,
    review jsonb NOT NULL,
    signed_by text NOT NULL REFERENCES users(username),
    opened_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT table_openings_edition_fkey
        FOREIGN KEY (event, edition) REFERENCES roster_editions(event, edition),
    -- 同一桌在同一稿、同一摆位状态下只可能有一张单（重试由应用层幂等返回）。
    CONSTRAINT table_openings_state_ux
        UNIQUE (event, hall, table_code, edition, placement_sha256, placement_watermark)
);
CREATE INDEX IF NOT EXISTS table_openings_table_idx
    ON table_openings(event, hall, table_code, id DESC);
