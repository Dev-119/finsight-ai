import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

export type PricePoint = { date: string; close: number; open?: number; high?: number; low?: number; volume?: number };
export type MarketCitation = {
  id: string;
  data?: { symbol?: string; region?: string; currency?: string; adjusted?: boolean; price_series?: PricePoint[] };
};

export default function MarketChart({ source }: { source: MarketCitation }) {
  const data = source.data?.price_series ?? [];
  if (!data.length) return null;
  const first = data[0].date;
  const latest = data[data.length - 1].date;
  const priceUnit = source.data?.currency && source.data.currency !== 'provider currency not specified' ? source.data.currency : 'provider units';
  return <section className="market-chart">
    <div className="chart-heading"><div><span className="chart-kicker">HISTORICAL MARKET PERFORMANCE</span><h3>{source.data?.symbol ?? 'Price history'} <span>· daily close in {priceUnit}</span></h3></div><span className="chart-asof">AS OF {latest}</span></div>
    <div className="chart-wrap"><ResponsiveContainer width="100%" height={225}><AreaChart data={data} margin={{ top: 8, right: 10, left: 0, bottom: 0 }}>
      <defs><linearGradient id="priceFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#82d6a4" stopOpacity={0.25}/><stop offset="95%" stopColor="#82d6a4" stopOpacity={0}/></linearGradient></defs>
      <CartesianGrid stroke="#2b3630" strokeDasharray="3 5" vertical={false}/>
      <XAxis dataKey="date" tickFormatter={(value: string) => value.slice(5)} minTickGap={30} tick={{ fill: '#819087', fontSize: 9 }} axisLine={{ stroke: '#354139' }} tickLine={false}/>
      <YAxis domain={['auto', 'auto']} width={55} tickFormatter={(value: number) => Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 })} tick={{ fill: '#819087', fontSize: 9 }} axisLine={false} tickLine={false}/>
      <Tooltip labelFormatter={(value) => `Market date · ${value}`} formatter={(value) => [Number(value).toLocaleString(undefined, { maximumFractionDigits: 4 }), 'Raw close']} contentStyle={{ background: '#202923', border: '1px solid #3b4b40', borderRadius: 6, color: '#dfe9e1', fontSize: 11 }} labelStyle={{ color: '#a9b9ad', marginBottom: 4 }}/>
      <Area type="monotone" dataKey="close" stroke="#8bd8a8" strokeWidth={1.7} fill="url(#priceFill)" activeDot={{ r: 3, strokeWidth: 0 }} isAnimationActive={false}/>
    </AreaChart></ResponsiveContainer></div>
    <div className="chart-foot"><span>{first} — {latest} · {data.length} daily observations</span><span>Historical raw closes · not real-time or split-adjusted</span></div>
  </section>;
}
