// 由 web/scripts/gen-types.mjs 從 contracts/openapi.v2.json 產生，勿手改；重產：pnpm -C web gen:types
export type paths = Record<string, never>;
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        AnomalyRow: {
            adjusted_return: number;
            close: number;
            date: string;
            held: boolean;
            prev_close: number;
            prev_date: string;
            reason: "limit" | "relisted";
            symbol: string;
        };
        AppliedCostV2: {
            category: "stock" | "etf" | "etn" | "bond_etf";
            commission_rate: number;
            effective_from: string;
            effective_to: string | null;
            min_commission_twd: number;
            sell_tax_rate: number;
            slippage_bps: number;
            status: "enacted" | "pending_legislation";
        };
        BacktestJob: {
            data_version: string | null;
            error: components["schemas"]["JobError"] | null;
            finished_at: string | null;
            job_id: string;
            kind: "backtest" | "optimization";
            legacy: boolean;
            name: string;
            pinned: boolean;
            progress: components["schemas"]["JobProgress"] | null;
            queue_position: number | null;
            request_id: string | null;
            result: components["schemas"]["BacktestResult"] | components["schemas"]["OptimizeResult"] | null;
            spec: components["schemas"]["StrategySpec"] | components["schemas"]["OptimizeSpec"];
            started_at: string | null;
            state: "queued" | "running" | "done" | "failed" | "cancelled";
            submitted_at: string;
        };
        BacktestList: {
            items: components["schemas"]["BacktestListItem"][];
            next_offset: number | null;
            total: number;
        };
        BacktestListItem: {
            data_version: string | null;
            error: components["schemas"]["JobError"] | null;
            finished_at: string | null;
            job_id: string;
            kind: "backtest" | "optimization";
            label: string;
            legacy: boolean;
            name: string;
            period: components["schemas"]["Span"];
            pinned: boolean;
            progress: components["schemas"]["JobProgress"] | null;
            state: "queued" | "running" | "done" | "failed" | "cancelled";
            submitted_at: string;
            summary: components["schemas"]["RunSummary"] | null;
        };
        BacktestResult: {
            anomalies: components["schemas"]["AnomalyRow"][];
            capital_twd: number;
            conventions: components["schemas"]["ConventionsV2"];
            costs_applied: components["schemas"]["AppliedCostV2"][];
            curve: components["schemas"]["ResultCurve"];
            data_version: string;
            exit_reasons: components["schemas"]["ExitReasonRow"][];
            limitations: string[];
            metrics: components["schemas"]["ResultMetricsV2"];
            monthly: components["schemas"]["MonthRow"][];
            orders: components["schemas"]["OrderStats"];
            period: components["schemas"]["ResultPeriodV2"];
            /** @constant */
            schema_version: 2;
            spec_hash: string;
            symbols: components["schemas"]["SymbolRow"][];
            universe: components["schemas"]["ResultUniverse"];
            yearly: components["schemas"]["YearRow"][];
        };
        BacktestTrades: {
            items: components["schemas"]["TradeRow"][];
            job_id: string;
            limit: number;
            offset: number;
            total: number;
        };
        BacktestUpdate: {
            name?: string;
            pinned?: boolean;
        };
        BestTrial: {
            holdout: components["schemas"]["TrialMetrics"] | null;
            holdout_benchmark: number | null;
            in_sample: components["schemas"]["TrialMetrics"];
            params: {
                [key: string]: number | string | boolean;
            };
            spec: components["schemas"]["StrategySpec"];
        };
        BlockCall: {
            block: string;
            params?: {
                [key: string]: number | string | boolean | string[];
            };
        };
        BlockParam: {
            choices: components["schemas"]["Choice"][] | null;
            default: number | string | string[] | null;
            description: string;
            max: number | null;
            min: number | null;
            name: string;
            step: number | null;
            title: string;
            type: "int" | "float" | "choice" | "symbols";
            unit: string | null;
        };
        CatalogExecution: {
            accepts: ("prior" | "close" | "evening")[];
            id: "next_open" | "next_close" | "same_close";
            title: string;
        };
        CatalogField: {
            available: "prior" | "close" | "evening";
            available_text: string;
            id: string;
            source: string;
            title: string;
        };
        CatalogMetric: {
            definition: string;
            id: string;
            title: string;
        };
        Choice: {
            title: string;
            value: string;
        };
        ConventionsV2: {
            benchmark: "taiex_total_return" | "unavailable";
            /** @constant */
            direction: "long_only";
            execution: "next_open" | "next_close" | "same_close";
            /** @default false */
            price_limits?: boolean;
            returns: "backward_adjusted_total_return" | "unadjusted_price_return";
        };
        CostSpecV2: {
            category_override?: ("stock" | "etf" | "etn" | "bond_etf") | null;
            /** @default 1 */
            commission_discount?: number;
            /** @default 20 */
            min_commission_twd?: number;
            /**
             * @default cost_schedule.json@1
             * @constant
             */
            schedule?: "cost_schedule.json@1";
        };
        CurveMetrics: {
            annual_return: number;
            calmar: number | null;
            longest_drawdown_days: number;
            max_drawdown: number;
            sharpe: number | null;
            sortino: number | null;
            total_return: number;
            volatility: number;
        };
        DeflatedSharpe: {
            expected_max: number;
            observed: number;
            probability: number;
            significant: boolean;
            trials: number;
        };
        ExecutionSpec: {
            /**
             * @default 1
             * @enum {integer}
             */
            lot?: 1 | 1000;
            /**
             * @default next_open
             * @enum {string}
             */
            price?: "next_open" | "next_close" | "same_close";
            /** @default false */
            price_limits?: boolean;
            /** @default 0 */
            slippage_bps?: number;
        };
        ExitReasonRow: {
            count: number;
            net_profit_twd: number;
            reason: "signal" | "stop_loss" | "take_profit" | "trailing_stop" | "max_hold" | "rank_out" | "delisted" | "atr_stop" | "breakeven" | "profit_lock" | "atr_trail" | "stale_exit" | "time_exit";
        };
        JobError: {
            error_type: string;
            message: string;
        };
        JobProgress: {
            done: number;
            label: string;
            total: number;
        };
        MonthRow: {
            benchmark_return: number | null;
            month: number;
            net_return: number;
            year: number;
        };
        NetMetrics: {
            annual_return: number;
            calmar: number | null;
            commission_twd: number;
            exposure: number;
            longest_drawdown_days: number;
            max_drawdown: number;
            max_position_weight?: number | null;
            net_profit_twd: number;
            sharpe: number | null;
            slippage_twd: number;
            sortino: number | null;
            tax_twd: number;
            total_cost_twd: number;
            total_return: number;
            turnover_annual: number;
            volatility: number;
        };
        OptimizeConstraints: {
            max_drawdown?: number | null;
            /** @default 30 */
            min_trades?: number;
        };
        OptimizeResult: {
            axes: components["schemas"]["ResultAxis"][];
            best: components["schemas"]["BestTrial"] | null;
            completed: number;
            data_version: string;
            deflated_sharpe: components["schemas"]["DeflatedSharpe"] | null;
            holdout_views: number;
            invalid: number;
            limitations: string[];
            objective: "sharpe" | "annual_return" | "calmar" | "sortino" | "profit_factor";
            partial: boolean;
            periods: components["schemas"]["SearchPeriods"];
            planned: number;
            /** @constant */
            schema_version: 1;
            spec_hash: string;
            stability: components["schemas"]["Stability"] | null;
            trials: components["schemas"]["Trial"][];
            walk_forward: components["schemas"]["WalkForward"] | null;
        };
        OptimizeSpec: {
            base: components["schemas"]["StrategySpec"];
            constraints?: components["schemas"]["OptimizeConstraints"];
            /** @default 1000 */
            max_trials?: number;
            /**
             * @default grid
             * @enum {string}
             */
            method?: "grid" | "random";
            /**
             * @default sharpe
             * @enum {string}
             */
            objective?: "sharpe" | "annual_return" | "calmar" | "sortino" | "profit_factor";
            ordered?: string[][];
            /** @constant */
            schema_version: 1;
            /** @default 1 */
            seed?: number;
            space: components["schemas"]["SearchAxis"][];
            validation?: components["schemas"]["OptimizeValidation"];
        };
        OptimizeValidation: {
            /** @default 2 */
            holdout_years?: number;
            /** @default 1 */
            test_years?: number;
            /** @default 5 */
            train_years?: number;
            /** @default true */
            walk_forward?: boolean;
        };
        OrderStats: {
            avg_holding_days: number | null;
            avg_loss_twd: number | null;
            avg_return: number | null;
            avg_win_twd: number | null;
            buy_orders: number;
            closed_trades: number;
            /** @default 0 */
            delayed_limit_down?: number;
            open_positions: number;
            profit_factor: number | null;
            sell_orders: number;
            unfilled_cash: number;
            /** @default 0 */
            unfilled_limit_up?: number;
            unfilled_lot: number;
            win_rate: number | null;
        };
        PortfolioSpec: {
            /** @default 1 */
            max_positions?: number;
            max_weight?: number | null;
            /**
             * @default after_reset
             * @enum {string}
             */
            reentry?: "after_reset" | "immediate";
        };
        ResultAxis: {
            path: string;
            title: string;
            unit: string | null;
            values: (number | string | boolean)[];
        };
        ResultCurve: {
            benchmark: (number | null)[];
            buy_and_hold: number[] | null;
            date: string[];
            drawdown: number[];
            equity: number[];
        };
        ResultMetricsV2: {
            benchmark: components["schemas"]["CurveMetrics"] | null;
            buy_and_hold: components["schemas"]["CurveMetrics"] | null;
            excess_annual_return: number | null;
            net: components["schemas"]["NetMetrics"];
        };
        ResultPeriodV2: {
            bars: number;
            end: string;
            start: string;
        };
        ResultUniverse: {
            label: string;
            symbols: number;
            traded: number;
        };
        RunSummary: {
            annual_return: number | null;
            closed_trades: number | null;
            max_drawdown: number | null;
            net_profit_twd: number | null;
            sharpe: number | null;
            total_return: number | null;
            trials: number | null;
        };
        SearchAxis: {
            also?: string[];
            path: string;
            values: (number | string | boolean)[];
        };
        SearchPeriods: {
            holdout: components["schemas"]["Span"] | null;
            search: components["schemas"]["Span"];
        };
        Span: {
            end: string;
            start: string;
        };
        SpecPeriod: {
            end: string;
            start: string;
        };
        Stability: {
            best: number;
            neighbor_median: number | null;
            neighbors: number;
            warning: boolean;
        };
        StrategyBlock: {
            available: "prior" | "close" | "evening";
            description: string;
            fields: string[];
            id: string;
            kind: "universe" | "entry" | "filter" | "ranking" | "weight" | "exit";
            ordered: string[][];
            params: components["schemas"]["BlockParam"][];
            title: string;
        };
        StrategyCatalog: {
            blocks: components["schemas"]["StrategyBlock"][];
            executions: components["schemas"]["CatalogExecution"][];
            fields: components["schemas"]["CatalogField"][];
            metrics: components["schemas"]["CatalogMetric"][];
            /** @constant */
            schema_version: 1;
        };
        StrategySpec: {
            /** @default 1000000 */
            capital_twd?: number;
            cost?: components["schemas"]["CostSpecV2"];
            entry: components["schemas"]["BlockCall"];
            execution?: components["schemas"]["ExecutionSpec"];
            exits?: components["schemas"]["BlockCall"][];
            filters?: components["schemas"]["BlockCall"][];
            /** @default  */
            name?: string;
            period: components["schemas"]["SpecPeriod"];
            portfolio?: components["schemas"]["PortfolioSpec"];
            ranking?: components["schemas"]["BlockCall"] | null;
            /** @constant */
            schema_version: 2;
            /**
             * @default 1d
             * @enum {string}
             */
            timeframe?: "1d" | "1w" | "1mo";
            universe: components["schemas"]["BlockCall"];
            weight?: components["schemas"]["BlockCall"] | null;
        };
        SymbolRow: {
            category: "stock" | "etf" | "etn" | "bond_etf";
            closed_trades: number;
            name: string;
            net_profit_twd: number;
            open: boolean;
            symbol: string;
            win_rate: number | null;
        };
        TradeRow: {
            entry_amount: number;
            entry_cost: number;
            entry_date: string;
            entry_price: number;
            entry_shares: number;
            exit_amount: number | null;
            exit_cost: number | null;
            exit_date: string | null;
            exit_price: number | null;
            exit_reason: ("signal" | "stop_loss" | "take_profit" | "trailing_stop" | "max_hold" | "rank_out" | "delisted" | "atr_stop" | "breakeven" | "profit_lock" | "atr_trail" | "stale_exit" | "time_exit") | null;
            exit_shares: number | null;
            holding_days: number;
            id: number;
            last_price: number;
            name: string;
            net_profit_twd: number;
            net_return: number;
            signal_date: string;
            status: "closed" | "open";
            symbol: string;
        };
        Trial: {
            eligible: boolean;
            metrics: components["schemas"]["TrialMetrics"];
            objective: number | null;
            params: {
                [key: string]: number | string | boolean;
            };
            rank: number;
        };
        TrialMetrics: {
            annual_return: number;
            calmar: number | null;
            closed_trades: number;
            max_drawdown: number;
            profit_factor: number | null;
            sharpe: number | null;
            sortino: number | null;
            total_return: number;
        };
        WalkForward: {
            benchmark_annual_return: number | null;
            curve: components["schemas"]["WalkForwardCurve"];
            metrics: components["schemas"]["TrialMetrics"];
            windows: components["schemas"]["WalkForwardWindow"][];
        };
        WalkForwardCurve: {
            benchmark: (number | null)[];
            date: string[];
            equity: number[];
        };
        WalkForwardWindow: {
            params: {
                [key: string]: number | string | boolean;
            } | null;
            test: components["schemas"]["Span"];
            test_benchmark_return: number | null;
            test_closed_trades: number;
            test_return: number;
            train: components["schemas"]["Span"];
            train_objective: number | null;
        };
        YearRow: {
            benchmark_return: number | null;
            closed_trades: number;
            excess_return: number | null;
            max_drawdown: number;
            net_profit_twd: number;
            net_return: number;
            partial: boolean;
            year: number;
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
