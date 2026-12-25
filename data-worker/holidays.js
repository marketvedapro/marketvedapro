// NSE weekday trading holidays still ahead (add next year's list when NSE publishes it)
// 2027: NSE circular dated 22 Dec 2026
export const HOLIDAYS = ["2026-12-25", "2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14", "2027-04-15", "2027-04-19", "2027-05-17", "2027-06-16", "2027-10-29"];
export const shutDay = d => { const w = d.getUTCDay(); return w === 0 || w === 6 || HOLIDAYS.includes(d.toISOString().slice(0, 10)); };
