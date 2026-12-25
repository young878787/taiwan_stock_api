// 由 web/scripts/gen-types.mjs 從 contracts/openapi.v2.json 產生，勿手改；重產：pnpm -C web gen:types
export type paths = Record<string, never>;
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        AdjustEvent: {
            ex_date: string;
            kind: "cash_dividend" | "stock_dividend" | "cash_and_stock" | "capital_reduction" | "split" | "other";
            prev_close: number;
            ref_price: number;
        };
        Alert: {
            first_at: string;
            id: number;
            key: string;
            last_at: string;
            light: "yellow" | "red";
            message: string;
            resolved_at: string | null;
            rule: string;
            run_id?: string | null;
            state: "open" | "resolved";
        };
        AlertsResponse: {
            alerts: components["schemas"]["Alert"][];
        };
        AppliedCost: {
            commission_rate: number;
            effective_from: string;
            effective_to: string | null;
            sell_tax_rate: number;
            slippage_bps?: number;
            status: "enacted" | "pending_legislation";
        };
        AuthUser: {
            role: "admin" | "member";
            user_id: string;
            username: string;
        };
        BacktestJob: {
            error?: components["schemas"]["JobError"] | null;
            finished_at?: string | null;
            job_id: string;
            request_id?: string;
            result?: components["schemas"]["BacktestResult"] | null;
            spec?: components["schemas"]["StrategySpec"];
            started_at?: string | null;
            state: "queued" | "running" | "done" | "failed";
            submitted_at?: string;
        };
        BacktestResult: {
            category: "stock" | "etf" | "etn" | "bond_etf";
            conventions: components["schemas"]["Conventions"];
            costs_applied: components["schemas"]["AppliedCost"][];
            data_version: string;
            equity: components["schemas"]["EquityCurve"];
            limitations: string[];
            metrics: components["schemas"]["ResultMetrics"];
            period: components["schemas"]["ResultPeriod"];
            /** @constant */
            schema_version: 1;
            spec_hash: string;
            symbol: string;
            trades: components["schemas"]["Trade"][];
        };
        BarsColumns: {
            close: (number | null)[];
            date: string[];
            high: (number | null)[];
            low: (number | null)[];
            open: (number | null)[];
            turnover_twd: (number | null)[];
            volume_shares: (number | null)[];
        };
        BarsResponse: {
            adjust: "none" | "forward";
            columns: components["schemas"]["BarsColumns"];
            data_version: string;
            /** @constant */
            interval: "1d";
            /** @constant */
            schema_version: 1;
            symbol: string;
        };
        ChunkInfo: {
            bytes: number;
            first_date: string | null;
            last_date: string | null;
            part: "tail" | "hist";
            rows: number;
            sha256: string;
            url: string;
        };
        Conventions: {
            benchmark: "taiex_total_return" | "equal_weight_fallback" | "unavailable";
            /** @constant */
            direction: "long_only";
            /** @constant */
            execution: "signal_t_close_effective_t1";
            returns: "backward_adjusted_total_return" | "unadjusted_price_return";
        };
        CostSpec: {
            category_override?: ("stock" | "etf" | "etn" | "bond_etf") | null;
            /**
             * @default cost_schedule.json@1
             * @constant
             */
            schedule?: "cost_schedule.json@1";
            /** @default 0 */
            slippage_bps?: number;
        };
        DrawingItem: {
            created_at: string;
            created_mode: "raw" | "forward";
            id: string;
            /** @default false */
            locked?: boolean;
            params?: components["schemas"]["DrawingParams"];
            points: components["schemas"]["DrawingPoint"][];
            style?: components["schemas"]["DrawingStyle"];
            text?: string;
            tool: "trend_line" | "ray" | "horizontal_line" | "horizontal_ray" | "vertical_line" | "cross_line" | "arrow" | "parallel_channel" | "rectangle" | "ellipse" | "triangle" | "polyline" | "brush" | "highlighter" | "fib_retracement" | "fib_extension" | "fib_channel" | "long_position" | "short_position" | "text" | "callout" | "price_label" | "measure" | "limit_price";
            updated_at?: string;
            /** @default true */
            visible?: boolean;
            /** @default 0 */
            z?: number;
        };
        DrawingOp: {
            base_rev: number;
            id?: string;
            item?: components["schemas"]["DrawingItem"];
            op_id: string;
            type: "put" | "delete";
        };
        DrawingOpResult: {
            id: string;
            item?: components["schemas"]["DrawingItem"];
            op_id: string;
            rev: number;
            status: "applied" | "duplicate" | "conflict";
        };
        DrawingOpsRequest: {
            client_id: string;
            ops: components["schemas"]["DrawingOp"][];
        };
        DrawingOpsResponse: {
            results: components["schemas"]["DrawingOpResult"][];
            rev: number;
            symbol: string;
        };
        DrawingParams: {
            /** @default false */
            extend_left?: boolean;
            /** @default false */
            extend_right?: boolean;
            levels?: number[];
            /** @default true */
            middle_line?: boolean;
            qty_lots?: number;
        };
        DrawingPoint: {
            clock?: string;
            offset?: number;
            price_raw: number;
            time: string;
        };
        DrawingSet: {
            deleted?: string[];
            /** @constant */
            interval: "1d";
            items: components["schemas"]["DrawingItem"][];
            rev?: number;
            /** @constant */
            schema_version: 2;
            since_rev?: number;
            symbol: string;
            updated_at?: string;
        };
        DrawingStyle: {
            color?: string;
            dash?: "solid" | "dashed" | "dotted";
            fill?: string;
            font_size?: number;
            width?: number;
        };
        EquityCurve: {
            benchmark: (number | null)[];
            buy_and_hold?: number[];
            date: string[];
            gross: number[];
            net: number[];
        };
        ErrorBody: {
            detail: string | unknown[];
            request_id?: string;
        };
        HealthReason: {
            detail: string;
            light: "yellow" | "red";
            rule: string;
        };
        IndicatorCatalog: {
            conventions: string[];
            indicators: components["schemas"]["IndicatorDefinition"][];
            /** @constant */
            schema_version: 1;
            tolerance: components["schemas"]["IndicatorTolerance"];
        };
        IndicatorComputeRequest: {
            /**
             * @default none
             * @enum {string}
             */
            adjust?: "none" | "forward";
            end?: string;
            indicators: components["schemas"]["IndicatorSpec"][];
            start?: string;
            symbol: string;
        };
        IndicatorComputeResponse: {
            adjust: "none" | "forward";
            data_version: string;
            date: string[];
            results: components["schemas"]["IndicatorResult"][];
            /** @constant */
            schema_version: 1;
            symbol: string;
        };
        IndicatorDefinition: {
            category?: "trend" | "momentum" | "volatility" | "volume";
            constraints?: string[];
            formula: string;
            id: string;
            inputs: ("source" | "open" | "high" | "low" | "close" | "volume_shares")[];
            keywords?: string[];
            name: string;
            outputs: components["schemas"]["IndicatorOutput"][];
            pane: "main" | "sub" | "volume";
            params: components["schemas"]["IndicatorParam"][];
            short_name?: string;
            summary?: string;
            warmup: {
                [key: string]: string;
            };
        };
        IndicatorOutput: {
            label?: string;
            name: string;
        };
        IndicatorParam: {
            default: number | string;
            label?: string;
            max?: number;
            min?: number;
            name: string;
            type: "integer" | "number" | "enum";
            values?: string[];
        };
        IndicatorResult: {
            id: string;
            outputs: {
                [key: string]: (number | null)[];
            };
            params: {
                [key: string]: unknown;
            };
        };
        IndicatorSpec: {
            id: string;
            params: {
                [key: string]: unknown;
            };
        };
        IndicatorTolerance: {
            abs_or_rel: number;
            rule: string;
        };
        InstitutionalChips: {
            columns: components["schemas"]["InstitutionalColumns"];
            data_version: string;
            /** @constant */
            kind: "institutional";
            /** @constant */
            schema_version: 1;
            symbol: string;
        };
        InstitutionalColumns: {
            date: string[];
            dealer_buy: (number | null)[];
            dealer_sell: (number | null)[];
            foreign_buy: (number | null)[];
            foreign_sell: (number | null)[];
            investment_trust_buy: (number | null)[];
            investment_trust_sell: (number | null)[];
        };
        IntradayBarsResponse: {
            columns: components["schemas"]["IntradayColumns"];
            data_version: string;
            /** @constant */
            interval: "15m";
            live_date: string | null;
            /** @constant */
            schema_version: 1;
            symbol: string;
        };
        IntradayColumns: {
            close: number[];
            complete: boolean[];
            high: number[];
            low: number[];
            open: number[];
            time: string[];
            volume_shares: number[];
        };
        JobError: {
            error_type: string;
            message: string;
        } & {
            [key: string]: unknown;
        };
        JobRun: {
            attempt: number;
            error_type: ("network" | "rate_limited" | "upstream_not_ready" | "holiday" | "upstream_schema_changed" | "quality_gate" | "data_conflict" | "bug") | null;
            finished_at: string | null;
            job: string;
            message?: string | null;
            rows?: number | null;
            run_id: string;
            started_at: string | null;
            state: "scheduled" | "running" | "success" | "skipped_holiday" | "retry_wait" | "failed" | "quarantined";
            trade_date: string | null;
            trigger?: "schedule" | "catch_up" | "chained" | "manual";
        };
        JobRunsResponse: {
            runs: components["schemas"]["JobRun"][];
        };
        JobSummary: {
            job: string;
            last_failure_at: string | null;
            last_run_id: string | null;
            last_state: ("scheduled" | "running" | "success" | "skipped_holiday" | "retry_wait" | "failed" | "quarantined") | null;
            last_success_at: string | null;
        };
        Layout: {
            adjust: "none" | "forward";
            /**
             * @default candle
             * @enum {string}
             */
            chart_type?: "candle" | "hollow" | "ohlc" | "area";
            chips?: components["schemas"]["LayoutChips"][];
            compare?: components["schemas"]["LayoutCompare"][];
            id: string;
            indicators: components["schemas"]["LayoutIndicator"][];
            interval: "15m" | "1h" | "4h" | "1d" | "1w" | "1mo";
            /** @default false */
            invert_scale?: boolean;
            marks?: components["schemas"]["LayoutMarks"];
            name: string;
            /**
             * @default linear
             * @enum {string}
             */
            price_scale?: "linear" | "log" | "percent";
            /** @constant */
            schema_version: 1;
            updated_at: string;
        };
        LayoutChips: {
            kind: "institutional" | "margin";
            pane?: components["schemas"]["PaneState"];
            series: "total" | "foreign" | "investment_trust" | "dealer" | "margin_balance" | "short_balance" | "short_ratio";
            /** @default true */
            visible?: boolean;
        };
        LayoutCompare: {
            color: string;
            symbol: string;
            /** @default true */
            visible?: boolean;
        };
        LayoutIndicator: {
            color_index?: number;
            id: string;
            line?: {
                [key: string]: components["schemas"]["LineStyle"];
            };
            pane?: components["schemas"]["PaneState"];
            params: {
                [key: string]: unknown;
            };
            style?: {
                [key: string]: string;
            };
            /** @default true */
            visible?: boolean;
        };
        LayoutListResponse: {
            layouts: components["schemas"]["Layout"][];
        };
        LayoutMarks: {
            /** @default true */
            ex_dividend?: boolean;
        };
        LineStyle: {
            dash?: "solid" | "dashed" | "dotted";
            width?: number;
        };
        LiveBar: {
            close: number;
            complete: boolean;
            high: number;
            low: number;
            open: number;
            time: string;
            volume_shares: number;
        };
        LiveFocusRequest: {
            client_id: string;
            symbol: string;
        };
        LiveQuote: {
            bar: components["schemas"]["LiveBar"] | null;
            base: number | null;
            close: number | null;
            date: string;
            high: number | null;
            low: number | null;
            open: number | null;
            prev_close: number | null;
            symbol: string;
            time: string;
            volume_shares: number;
        };
        LiveQuotesResponse: {
            quotes: components["schemas"]["LiveQuote"][];
            /** @constant */
            schema_version: 1;
            status: components["schemas"]["LiveStatus"];
        };
        LiveStatus: {
            as_of: string | null;
            delay_s: number | null;
            reason: ("failures" | "daily_limit" | "stale" | "starting") | null;
            state: "off" | "closed" | "live" | "delayed" | "down";
        };
        LogEvent: {
            category: "scheduler" | "ingest" | "quality" | "serving" | "api" | "backtest" | "shioaji" | "audit" | "alert";
            duration_ms?: number | null;
            error_type?: ("network" | "rate_limited" | "upstream_not_ready" | "holiday" | "upstream_schema_changed" | "quality_gate" | "data_conflict" | "bug") | null;
            event: string;
            exc?: string | null;
            extra?: {
                [key: string]: unknown;
            };
            job?: string | null;
            level: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL";
            logger: string;
            msg: string;
            payload_path?: string | null;
            request_id?: string | null;
            rows?: number | null;
            run_id?: string | null;
            /**
             * @default 1
             * @constant
             */
            schema_version?: 1;
            source?: ("twse" | "tpex" | "finmind" | "shioaji" | "yfinance" | "mis" | "fugle" | "internal") | null;
            symbol?: string | null;
            trade_date?: string | null;
            ts: string;
        };
        LoginRequest: {
            password: string;
            username: string;
        };
        LogsResponse: {
            events: components["schemas"]["LogEvent"][];
            truncated: boolean;
        };
        MarginChips: {
            columns: components["schemas"]["MarginColumns"];
            data_version: string;
            /** @constant */
            kind: "margin";
            /** @constant */
            schema_version: 1;
            symbol: string;
        };
        MarginColumns: {
            date: string[];
            margin_balance: (number | null)[];
            margin_buy: (number | null)[];
            margin_sell: (number | null)[];
            short_balance: (number | null)[];
            short_cover: (number | null)[];
            short_sell: (number | null)[];
        };
        MarketCapItem: {
            close: number;
            industry: string | null;
            market: "TSE" | "OTC";
            market_cap_twd: number;
            name: string;
            price_date: string;
            rank: number;
            shares_issued: number;
            symbol: string;
        };
        MarketCapResponse: {
            as_of: string;
            data_version: string;
            eligible_count: number;
            items: components["schemas"]["MarketCapItem"][];
            market: "all" | "TSE" | "OTC";
            requested_date: string | null;
            /** @constant */
            schema_version: 1;
        };
        PaneState: {
            /** @default false */
            collapsed?: boolean;
            height?: number;
        };
        PasswordRequest: {
            current_password: string;
            new_password: string;
        };
        PerformanceMetrics: {
            annual_return: number;
            exposure?: number | null;
            max_drawdown: number;
            sharpe: number;
            total_return: number;
            trade_count?: number;
            volatility: number;
            win_rate?: number | null;
        };
        Preference: {
            key: "drawing_defaults" | "first_run" | "indicator_favorites" | "indicator_templates" | "recent_symbols" | "theme" | "watchlist_view";
            updated_at: string | null;
            value: unknown;
        };
        PreferenceRequest: {
            value: {
                [key: string]: unknown;
            } | unknown[] | string | number | boolean;
        };
        QueryBarsColumns: {
            close: (number | null)[];
            date: string[];
            high: (number | null)[];
            low: (number | null)[];
            market: (("TSE" | "OTC" | "EMG") | null)[];
            open: (number | null)[];
            symbol: string[];
            turnover_twd: (number | null)[];
            volume_shares: (number | null)[];
        };
        QueryBarsResponse: {
            columns: components["schemas"]["QueryBarsColumns"];
            data_version: string;
            next_cursor: string | null;
            /** @constant */
            schema_version: 1;
        };
        QueryInstitutional: {
            columns: components["schemas"]["QueryInstitutionalColumns"];
            data_version: string;
            /** @constant */
            kind: "institutional";
            next_cursor: string | null;
            /** @constant */
            schema_version: 1;
        };
        QueryInstitutionalColumns: {
            date: string[];
            dealer_buy: (number | null)[];
            dealer_sell: (number | null)[];
            foreign_buy: (number | null)[];
            foreign_sell: (number | null)[];
            investment_trust_buy: (number | null)[];
            investment_trust_sell: (number | null)[];
            symbol: string[];
        };
        QueryMargin: {
            columns: components["schemas"]["QueryMarginColumns"];
            data_version: string;
            /** @constant */
            kind: "margin";
            next_cursor: string | null;
            /** @constant */
            schema_version: 1;
        };
        QueryMarginColumns: {
            date: string[];
            margin_balance: (number | null)[];
            margin_buy: (number | null)[];
            margin_sell: (number | null)[];
            short_balance: (number | null)[];
            short_cover: (number | null)[];
            short_sell: (number | null)[];
            symbol: string[];
        };
        QuoteItem: {
            avg_volume_30d_shares: number | null;
            base: number | null;
            change: number | null;
            change_pct: number | null;
            close: number | null;
            date: string;
            ex_dividend: boolean;
            provisional: boolean;
            symbol: string;
            volume_shares: number | null;
        };
        QuotesResponse: {
            data_version: string;
            missing: string[];
            quotes: components["schemas"]["QuoteItem"][];
            /** @constant */
            schema_version: 1;
        };
        ResearchReport: {
            markdown: string;
            name: string;
            trades: string[];
        };
        ResearchReportSummary: {
            kind: "factor_report" | "backtest_report" | "exec_timing_report" | "oos_report" | "other";
            name: string;
            title: string;
            trades?: string[];
            updated_at: string;
        };
        ResearchReportsResponse: {
            reports: components["schemas"]["ResearchReportSummary"][];
        };
        ResultMetrics: {
            benchmark: components["schemas"]["PerformanceMetrics"] | null;
            buy_and_hold?: components["schemas"]["PerformanceMetrics"];
            excess_annual_return_net?: number | null;
            gross: components["schemas"]["PerformanceMetrics"];
            net: components["schemas"]["PerformanceMetrics"];
        };
        ResultPeriod: {
            bars: number;
            end: string;
            start: string;
        };
        StrategiesResponse: {
            /** @constant */
            schema_version: 1;
            templates: components["schemas"]["StrategyTemplate"][];
        };
        StrategySpec: {
            cost?: components["schemas"]["CostSpec"];
            /**
             * @default long_only
             * @constant
             */
            direction?: "long_only";
            end: string;
            /** @default 1000000 */
            initial_capital_twd?: number;
            params: {
                [key: string]: unknown;
            };
            /**
             * @default all_in
             * @constant
             */
            position_size?: "all_in";
            /** @constant */
            schema_version: 1;
            start: string;
            symbol: string;
            template: "ema_cross" | "macd_cross" | "rsi_band" | "breakout";
        };
        StrategyTemplate: {
            description: string;
            id: "ema_cross" | "macd_cross" | "rsi_band" | "breakout";
            params_schema: {
                [key: string]: unknown;
            };
            title: string;
        };
        SymbolListResponse: {
            data_version: string;
            /** @constant */
            schema_version: 1;
            symbols: components["schemas"]["SymbolListing"][];
        };
        SymbolListing: {
            category: "stock" | "etf" | "etn" | "bond_etf";
            delist_date: string | null;
            industry: string | null;
            list_date: string | null;
            market: "TSE" | "OTC" | "EMG";
            name: string;
            status: "active" | "delisted" | "suspended";
            symbol: string;
        };
        SymbolMeta: {
            adjust_events: components["schemas"]["AdjustEvent"][];
            category: "stock" | "etf" | "etn" | "bond_etf";
            chunks: components["schemas"]["ChunkInfo"][];
            data_version: string;
            delist_date?: string | null;
            industry?: string | null;
            last_date: string | null;
            list_date?: string | null;
            market: "TSE" | "OTC" | "EMG";
            name: string;
            provisional_volume_date: string | null;
            /** @constant */
            schema_version: 1;
            symbol: string;
            tick_rule: "stock" | "etf";
        };
        SystemStatus: {
            data_version: string | null;
            disk_free_gb: number | null;
            generated_at: string;
            heartbeat_age_s: number | null;
            jobs: components["schemas"]["JobSummary"][];
            open_alerts: number;
            overall: "green" | "yellow" | "red";
            reasons: components["schemas"]["HealthReason"][];
            tables: components["schemas"]["TableStatus"][];
        };
        TableStatus: {
            lag_trading_days: number | null;
            last_date: string | null;
            light: "green" | "yellow" | "red";
            table: string;
        };
        Trade: {
            entry_date: string;
            entry_price_raw: number;
            exit_date: string | null;
            exit_price_raw: number | null;
            holding_days: number;
            return_gross: number;
            return_net: number;
            status: "closed" | "open";
        };
        Watchlist: {
            id: string;
            name: string;
            sections?: components["schemas"]["WatchlistSection"][];
            symbols: string[];
            updated_at: string;
        };
        WatchlistListResponse: {
            watchlists: components["schemas"]["Watchlist"][];
        };
        WatchlistSection: {
            /** @default false */
            collapsed?: boolean;
            id: string;
            name: string;
            symbols: string[];
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export type operations = Record<string, never>;
