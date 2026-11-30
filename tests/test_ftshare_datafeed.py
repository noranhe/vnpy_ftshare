"""FTShare 历史数据服务单元测试。"""

from datetime import datetime
import threading

import pytest

from ftshare.exceptions import FtshareHTTPError
from vnpy.trader.constant import Exchange, Interval
from vnpy.trader.object import BarData, HistoryRequest

from vnpy_ftshare import Datafeed
from vnpy_ftshare.ftshare_datafeed import (
    CHINA_TZ,
    AssetKind,
    FtshareDatafeed,
    ResolvedInstrument,
    resolve_instrument,
    split_calendar_windows,
)


def to_millis(moment: datetime) -> int:
    """把测试里的北京时间转换成毫秒时间戳。"""
    return int(moment.timestamp() * 1000)


class FakeFtshareClient:
    """用于离线单测的 FTShare 假客户端。"""

    def __init__(self) -> None:
        """初始化调用记录与预设响应。"""
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.lock: threading.Lock = threading.Lock()
        self.responses: dict[str, list[object]] = {}

    def _record(
        self,
        name: str,
        params: dict[str, object],
    ) -> object:
        """记录一次调用并返回下一个预设响应。"""
        with self.lock:
            self.calls.append((name, params))
            queue: list[object] = self.responses.get(name, [])
            if queue:
                item: object = queue.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
        return []

    def stock_candlesticks(self, **kwargs: object) -> object:
        """模拟股票历史日 K。"""
        return self._record("stock_candlesticks", kwargs)

    def stock_minutes(self, **kwargs: object) -> object:
        """模拟股票历史分钟 K。"""
        return self._record("stock_minutes", kwargs)

    def stock_realtime_minute_kline(self, **kwargs: object) -> object:
        """模拟股票实时分钟 K。"""
        return self._record("stock_realtime_minute_kline", kwargs)

    def etf_candlesticks(self, **kwargs: object) -> object:
        """模拟 ETF 历史日 K。"""
        return self._record("etf_candlesticks", kwargs)

    def index_candlesticks(self, **kwargs: object) -> object:
        """模拟指数历史日 K。"""
        return self._record("index_candlesticks", kwargs)

    def convertible_bond_candlesticks(self, **kwargs: object) -> object:
        """模拟可转债历史日 K。"""
        return self._record("convertible_bond_candlesticks", kwargs)

    def futures_daily_kline(self, **kwargs: object) -> object:
        """模拟期货日 K。"""
        return self._record("futures_daily_kline", kwargs)

    def futures_minutes_single(self, **kwargs: object) -> object:
        """模拟期货单合约历史分钟 K。"""
        return self._record("futures_minutes_single", kwargs)

    def futures_minutes_realtime(self, **kwargs: object) -> object:
        """模拟期货实时分钟 K。"""
        return self._record("futures_minutes_realtime", kwargs)


def _make_feed(
    monkeypatch: pytest.MonkeyPatch,
    fake_client: FakeFtshareClient,
) -> FtshareDatafeed:
    """构造已初始化并注入假客户端的 FtshareDatafeed。"""
    monkeypatch.setattr(
        "vnpy_ftshare.ftshare_datafeed.ft.market_api",
        lambda **kwargs: fake_client,
    )
    feed: FtshareDatafeed = Datafeed()
    feed.password = "test-key"
    feed.inited = True
    return feed


@pytest.mark.parametrize(
    ("symbol", "exchange", "expected_kind", "expected_symbol", "expected_dom"),
    [
        ("600036", Exchange.SSE, AssetKind.STOCK, "600036.SH", False),
        ("000001", Exchange.SZSE, AssetKind.STOCK, "000001.SZ", False),
        ("920000", Exchange.BSE, AssetKind.STOCK, "920000.BJ", False),
        ("510300", Exchange.SSE, AssetKind.ETF, "510300.SH", False),
        ("158000", Exchange.SZSE, AssetKind.ETF, "158000.SZ", False),
        ("000300", Exchange.SSE, AssetKind.INDEX, "000300.SH", False),
        ("399001", Exchange.SZSE, AssetKind.INDEX, "399001.SZ", False),
        ("899050", Exchange.BSE, AssetKind.INDEX, "899050.BJ", False),
        ("113042", Exchange.SSE, AssetKind.CONVERTIBLE_BOND, "113042.SH", False),
        ("123107", Exchange.SZSE, AssetKind.CONVERTIBLE_BOND, "123107.SZ", False),
        ("rb2612", Exchange.SHFE, AssetKind.FUTURES, "rb2612", False),
        ("rb9999", Exchange.SHFE, AssetKind.FUTURES, "rb9999", True),
    ],
)
def test_resolve_instrument(
    symbol: str,
    exchange: Exchange,
    expected_kind: AssetKind,
    expected_symbol: str,
    expected_dom: bool,
) -> None:
    """验证各品种代码与交易所的路由结果。"""
    start: datetime = datetime(2026, 1, 1, tzinfo=CHINA_TZ)
    end: datetime = datetime(2026, 11, 25, tzinfo=CHINA_TZ)
    resolved: ResolvedInstrument | None = resolve_instrument(
        symbol,
        exchange,
        start,
        end,
    )
    assert resolved is not None
    assert resolved.kind == expected_kind
    assert resolved.ft_symbol == expected_symbol
    assert resolved.is_dominant is expected_dom


def test_unsupported_symbol_and_interval_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证不支持的代码、周期及 9999 主连查分钟时的错误提示。"""
    fake: FakeFtshareClient = FakeFtshareClient()
    feed: FtshareDatafeed = _make_feed(monkeypatch, fake)

    logs_symbol: list[str] = []
    req_bad_sym: HistoryRequest = HistoryRequest(
        symbol="AAPL",
        exchange=Exchange.NYSE,
        start=datetime(2026, 11, 1, tzinfo=CHINA_TZ),
        end=datetime(2026, 11, 10, tzinfo=CHINA_TZ),
        interval=Interval.DAILY,
    )
    assert feed.query_bar_history(req_bad_sym, logs_symbol.append) == []
    assert logs_symbol == ["FTShare查询K线数据失败：不支持的合约代码AAPL.NYSE"]

    logs_interval: list[str] = []
    req_bad_intv: HistoryRequest = HistoryRequest(
        symbol="600036",
        exchange=Exchange.SSE,
        start=datetime(2026, 11, 1, tzinfo=CHINA_TZ),
        end=datetime(2026, 11, 10, tzinfo=CHINA_TZ),
        interval=Interval.HOUR,
    )
    assert feed.query_bar_history(req_bad_intv, logs_interval.append) == []
    assert logs_interval == ["FTShare查询K线数据失败：不支持的时间周期1h"]

    logs_dom_min: list[str] = []
    req_dom_min: HistoryRequest = HistoryRequest(
        symbol="rb9999",
        exchange=Exchange.SHFE,
        start=datetime(2026, 11, 1, tzinfo=CHINA_TZ),
        end=datetime(2026, 11, 10, tzinfo=CHINA_TZ),
        interval=Interval.MINUTE,
    )
    assert feed.query_bar_history(req_dom_min, logs_dom_min.append) == []
    assert logs_dom_min == ["FTShare查询K线数据失败：不支持的时间周期1m"]
    assert fake.calls == []


def test_stock_minute_parsing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证股票分钟字段解析。"""
    fake: FakeFtshareClient = FakeFtshareClient()
    feed: FtshareDatafeed = _make_feed(monkeypatch, fake)

    bar_open_ms: int = to_millis(datetime(2026, 11, 20, 9, 30, tzinfo=CHINA_TZ))
    bar_end_ms: int = to_millis(datetime(2026, 11, 20, 9, 31, tzinfo=CHINA_TZ))
    fake.responses["stock_minutes"] = [
        [
            {
                "open": "43.7700",
                "high": "43.8900",
                "low": "43.6200",
                "close": "43.6500",
                "volume": 8353200,
                "turnover": "365500802.1000",
                "ts_millis_open": bar_open_ms,
                "ts_millis": bar_end_ms,
            }
        ]
    ]

    req_min: HistoryRequest = HistoryRequest(
        symbol="600036",
        exchange=Exchange.SSE,
        start=datetime(2026, 11, 20, 9, 0, tzinfo=CHINA_TZ),
        end=datetime(2026, 11, 20, 15, 0, tzinfo=CHINA_TZ),
        interval=Interval.MINUTE,
    )
    bars: list[BarData] = feed.query_bar_history(req_min)
    assert len(bars) == 1
    bar: BarData = bars[0]
    assert bar.symbol == "600036"
    assert bar.exchange == Exchange.SSE
    assert bar.gateway_name == "FTSHARE"
    assert bar.datetime == datetime(2026, 11, 20, 9, 30, tzinfo=CHINA_TZ)
    assert bar.open_price == 43.77
    assert bar.close_price == 43.65
    assert bar.volume == 8353200.0
    assert bar.turnover == 365500802.1
    assert "adjust_kind" not in fake.calls[0][1]
    assert "limit" not in fake.calls[0][1]


def test_futures_minute_split_and_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证期货分钟 3 天分段、时间平移 1 分钟与 503 自动重试。"""
    monkeypatch.setattr("vnpy_ftshare.ftshare_datafeed.time_module.sleep", lambda _: None)
    fake: FakeFtshareClient = FakeFtshareClient()
    feed: FtshareDatafeed = _make_feed(monkeypatch, fake)

    win1_end: int = to_millis(datetime(2026, 11, 2, 9, 1, tzinfo=CHINA_TZ))
    win2_end: int = to_millis(datetime(2026, 11, 5, 9, 1, tzinfo=CHINA_TZ))
    fake.responses["futures_minutes_single"] = [
        FtshareHTTPError(503, "https://example", "busy"),
        [
            {
                "datetime": win1_end,
                "open": 3051.0,
                "high": 3055.0,
                "low": 3048.0,
                "close": 3054.0,
                "volume": 100,
                "amount": 3052000.0,
                "open_interest": 5000.0,
            }
        ],
        [
            {
                "datetime": win2_end,
                "open": 3060.0,
                "high": 3065.0,
                "low": 3058.0,
                "close": 3062.0,
                "volume": 200,
                "amount": 6120000.0,
                "open_interest": 5100.0,
            }
        ],
    ]

    req: HistoryRequest = HistoryRequest(
        symbol="rb2612",
        exchange=Exchange.SHFE,
        start=datetime(2026, 11, 1, 0, 0, tzinfo=CHINA_TZ),
        end=datetime(2026, 11, 5, 15, 0, tzinfo=CHINA_TZ),
        interval=Interval.MINUTE,
    )
    bars: list[BarData] = feed.query_bar_history(req)
    assert len(bars) == 2
    assert bars[0].datetime == datetime(2026, 11, 2, 9, 0, tzinfo=CHINA_TZ)
    assert bars[1].datetime == datetime(2026, 11, 5, 9, 0, tzinfo=CHINA_TZ)
    assert bars[0].turnover == 3052000.0
    assert bars[0].open_interest == 5000.0
    assert len(fake.calls) == 3


def test_futures_daily_dominant_uses_v1_and_all_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证期货 9999 主连日 K 传入 rule_version='v1' 与全分页参数。"""
    fake: FakeFtshareClient = FakeFtshareClient()
    feed: FtshareDatafeed = _make_feed(monkeypatch, fake)

    fake.responses["futures_daily_kline"] = [
        [
            {
                "trade_date": 20261120,
                "open": 3036.0,
                "high": 3049.0,
                "low": 3028.0,
                "close": 3045.0,
                "volume": 591800,
                "amount": 17989918040.0,
                "open_interest": 1635148,
            }
        ]
    ]

    req: HistoryRequest = HistoryRequest(
        symbol="rb9999",
        exchange=Exchange.SHFE,
        start=datetime(2026, 11, 1, tzinfo=CHINA_TZ),
        end=datetime(2026, 11, 24, tzinfo=CHINA_TZ),
        interval=Interval.DAILY,
    )
    bars: list[BarData] = feed.query_bar_history(req)
    assert len(bars) == 1
    assert bars[0].datetime == datetime(2026, 11, 20, 0, 0, tzinfo=CHINA_TZ)
    call_name, call_kwargs = fake.calls[0]
    assert call_name == "futures_daily_kline"
    assert call_kwargs["rule_version"] == "v1"
    assert call_kwargs["all_pages"] is True
    assert call_kwargs["page_size"] == 500


def test_split_calendar_windows_non_overlapping() -> None:
    """验证自然日窗口切分不重叠且每段跨度不超过上限。"""
    start: datetime = datetime(2026, 11, 1, 9, 0, tzinfo=CHINA_TZ)
    end: datetime = datetime(2026, 11, 7, 15, 0, tzinfo=CHINA_TZ)
    windows: list[tuple[datetime, datetime]] = split_calendar_windows(start, end, 3)
    assert len(windows) == 3
    assert windows[0][0] == start
    assert windows[0][1].date().day == 3
    assert windows[1][0] == datetime(2026, 11, 4, 0, 0, tzinfo=CHINA_TZ)
    assert windows[1][1].date().day == 6
    assert windows[2][0] == datetime(2026, 11, 7, 0, 0, tzinfo=CHINA_TZ)
    assert windows[2][1] == end


def test_today_appends_realtime_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证结束时间覆盖今日时补充实时分钟。"""
    fake: FakeFtshareClient = FakeFtshareClient()
    feed: FtshareDatafeed = _make_feed(monkeypatch, fake)

    now: datetime = datetime.now(CHINA_TZ)
    today_start: datetime = now.replace(hour=0, minute=0, second=0, microsecond=0)
    finished_end: datetime = now.replace(second=0, microsecond=0)
    finished_open: datetime = finished_end.replace(second=0, microsecond=0)
    unfinished_end_ms: int = to_millis(finished_end) + 120000
    finished_end_ms: int = to_millis(finished_end)
    finished_open_ms: int = finished_end_ms - 60000

    fake.responses["stock_minutes"] = [[]]
    fake.responses["stock_realtime_minute_kline"] = [
        [
            {
                "symbol": "600036.SH",
                "items": [
                    {
                        "open": "43.0000",
                        "high": "43.1000",
                        "low": "42.9000",
                        "close": "43.0500",
                        "volume": 1000,
                        "turnover": "43050.0000",
                        "ts_millis_open": finished_open_ms,
                        "ts_millis": finished_end_ms,
                    },
                    {
                        "open": "43.0500",
                        "high": "43.0500",
                        "low": "43.0500",
                        "close": "43.0500",
                        "volume": 0,
                        "turnover": "0.0000",
                        "ts_millis_open": unfinished_end_ms - 60000,
                        "ts_millis": unfinished_end_ms,
                    },
                ],
                "total": 2,
            }
        ]
    ]

    req_min: HistoryRequest = HistoryRequest(
        symbol="600036",
        exchange=Exchange.SSE,
        start=today_start,
        end=finished_open,
        interval=Interval.MINUTE,
    )
    bars: list[BarData] = feed.query_bar_history(req_min)
    assert len(bars) == 2
    assert bars[0].close_price == 43.05
    assert bars[1].close_price == 43.05
    assert [name for name, _ in fake.calls] == [
        "stock_minutes",
        "stock_realtime_minute_kline",
    ]

