'use client';
// T-1601: the React Desk's live state for what its drawer shows (the shell's one drawer keeps the body it was opened
// with, so a drawer body reads the Desk's CURRENT reads, model, clock and row selection from here, never a copy taken
// at the click). DeskApp provides it around the page; nothing here reads or writes anything itself.
import {createContext, useContext} from 'react';

const DeskLiveContext = createContext(null);
export const DeskLiveProvider = DeskLiveContext.Provider;
/** {desk, reads, src, now, select(rowKey), readOnly, setTest(on)} of the Desk on this page (null outside the React Desk). */
export const useDeskLive = () => useContext(DeskLiveContext);
