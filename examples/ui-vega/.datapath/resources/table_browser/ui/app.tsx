import React from "react";
import {createRoot} from "react-dom/client";
import {Browser} from "./browser";
import {providersFor} from "./providers";
import "./tables.css";

const {workerQueryFields = []} = window as Window & {workerQueryFields?: string[]};
createRoot(document.body).render(<Browser providers={providersFor(workerQueryFields)}/>);
