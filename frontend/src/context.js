import { createContext, useContext } from "react";

export const ScoutContext = createContext(null);
export const useScout = () => useContext(ScoutContext);
