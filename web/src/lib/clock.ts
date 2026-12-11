// Simulated clock, extrapolated between frames so countdowns and cranes move smoothly.
let lastSim = 0;
let lastPerf = 0;
let speed = 60;

export function syncClock(simTime: number, spd?: number) {
  if (spd) speed = spd;
  // never jump backwards because of a late frame
  const predicted = simNow();
  if (simTime >= predicted - 2 || lastPerf === 0) {
    lastSim = simTime;
    lastPerf = performance.now();
  }
}

export function simNow(): number {
  if (lastPerf === 0) return lastSim;
  const t = lastSim + ((performance.now() - lastPerf) / 1000) * speed;
  return Math.min(t, lastSim + speed * 1.0); // don't run more than 1 s of wall past the data
}

export function getSpeed() {
  return speed;
}
