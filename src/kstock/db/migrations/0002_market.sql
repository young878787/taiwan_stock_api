-- 行情正本：欄位、順序與鍵同 kstock/models/schema.py（測試逐表比對）。文字鍵用 C 排序，與 Polars 相同。
-- 時間戳不帶時區：分K 與小時K 的慣例是「台北時間、無時區」。

CREATE TABLE market.daily (
    symbol text COLLATE "C" NOT NULL,
    market text,
    date date NOT NULL,
    open double precision,
    high double precision,
    low double precision,
    close double precision,
    volume_shares bigint,
    turnover_twd double precision,
    trade_count bigint,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX daily_date_idx ON market.daily (date);

CREATE TABLE market.institutional (
    symbol text COLLATE "C" NOT NULL,
    date date NOT NULL,
    foreign_buy double precision,
    foreign_sell double precision,
    investment_trust_buy double precision,
    investment_trust_sell double precision,
    dealer_buy double precision,
    dealer_sell double precision,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX institutional_date_idx ON market.institutional (date);

CREATE TABLE market.margin (
    symbol text COLLATE "C" NOT NULL,
    date date NOT NULL,
    margin_balance double precision,
    margin_buy double precision,
    margin_sell double precision,
    short_balance double precision,
    short_sell double precision,
    short_cover double precision,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX margin_date_idx ON market.margin (date);

CREATE TABLE market.issued_shares (
    symbol text COLLATE "C" NOT NULL,
    market text,
    date date NOT NULL,
    shares_issued bigint,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX issued_shares_date_idx ON market.issued_shares (date);

CREATE TABLE market.adj_event (
    symbol text COLLATE "C" NOT NULL,
    ex_date date NOT NULL,
    prev_close double precision,
    ref_price double precision,
    kind text,
    source text,
    PRIMARY KEY (symbol, ex_date)
);
CREATE INDEX adj_event_ex_date_idx ON market.adj_event (ex_date);

CREATE TABLE market.index_daily (
    index_id text COLLATE "C" NOT NULL,
    date date NOT NULL,
    open double precision,
    high double precision,
    low double precision,
    close double precision,
    source text,
    PRIMARY KEY (index_id, date)
);
CREATE INDEX index_daily_date_idx ON market.index_daily (date);

CREATE TABLE market.calendar (
    date date NOT NULL,
    is_trading_day boolean,
    market text COLLATE "C" NOT NULL,
    note text,
    source text,
    PRIMARY KEY (date, market)
);

CREATE TABLE market.instrument (
    symbol text COLLATE "C" NOT NULL,
    name text,
    market text,
    industry text,
    list_date date,
    delist_date date,
    status text,
    snapshot_date date,
    PRIMARY KEY (symbol)
);

CREATE TABLE market.hourly (
    symbol text COLLATE "C" NOT NULL,
    market text,
    date timestamp NOT NULL,
    open double precision,
    high double precision,
    low double precision,
    close double precision,
    volume_shares bigint,
    turnover_twd double precision,
    trade_count bigint,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX hourly_date_idx ON market.hourly (date);

CREATE TABLE market.bars_15m (
    symbol text COLLATE "C" NOT NULL,
    market text,
    date timestamp NOT NULL,
    open double precision,
    high double precision,
    low double precision,
    close double precision,
    volume_shares bigint,
    turnover_twd double precision,
    complete boolean,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX bars_15m_date_idx ON market.bars_15m (date);

-- 每個「表 × 年」對應的 Parquet 快取檔；無日期的參考表 year = 0
CREATE TABLE market.partition_state (
    table_name text COLLATE "C" NOT NULL,
    year integer NOT NULL,
    sha256 text NOT NULL,
    rows bigint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (table_name, year)
);

-- 目前的資料版本，只有一列；daily 還沒有資料時 data_version 為空
CREATE TABLE market.release (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    data_version text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO market.release DEFAULT VALUES;
