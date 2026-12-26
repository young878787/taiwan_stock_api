-- 月營收（ADR 0018）：date 是所屬月份的第一天，金額為元，可為負數
CREATE TABLE market.monthly_revenue (
    symbol text COLLATE "C" NOT NULL,
    market text,
    date date NOT NULL,
    revenue_twd bigint,
    last_month_twd bigint,
    last_year_twd bigint,
    industry text,
    first_seen date,
    source text,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX monthly_revenue_date_idx ON market.monthly_revenue (date);
