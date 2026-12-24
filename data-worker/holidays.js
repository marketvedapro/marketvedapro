// NSE weekday trading holidays still ahead (add next year's list when NSE publishes it)
export const HOLIDAYS = ["2026-12-25"];
export const shutDay = d => { const w = d.getUTCDay(); return w === 0 || w === 6 || HOLIDAYS.includes(d.toISOString().slice(0, 10)); };
