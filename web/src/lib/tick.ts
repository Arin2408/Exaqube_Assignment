import { create } from "zustand";
import { simNow } from "./clock";

// One shared 4 Hz tick for every countdown, instead of a timer per card.
export const useTick = create<{ now: number }>(() => ({ now: 0 }));
setInterval(() => useTick.setState({ now: simNow() }), 250);
