import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { CommandCenter } from "./views/CommandCenter";
import { AiInvestigationDetail } from "./views/AiInvestigationDetail";
import { AiInvestigations } from "./views/AiInvestigations";
import { DecisionDetail } from "./views/DecisionDetail";
import { DecisionHistory } from "./views/DecisionHistory";
import { DigitalTwinRunner } from "./views/DigitalTwinRunner";
import { RlComparison } from "./views/RlComparison";
import { StationAgent } from "./views/StationAgent";
import { AgentConsole } from "./views/ops/AgentConsole";
import { Assistant } from "./views/ops/Assistant";
import { Dispatch } from "./views/ops/Dispatch";
import { HighValue } from "./views/ops/HighValue";
import { Closeout } from "./views/ops/Closeout";
import { Inbound } from "./views/ops/Inbound";
import { TripTracking } from "./views/ops/TripTracking";
import { OutboundOverview, Pick, Stage } from "./views/ops/Outbound";
import { Packages } from "./views/ops/Packages";
import PlanVsActual from "./views/ops/PlanVsActual";
import Rotation from "./views/ops/Rotation";
import { Settings } from "./views/ops/Settings";
import { ShiftReport } from "./views/ops/ShiftReport";
import { Associates, Labor } from "./views/ops/People";
import { AssociatePerformancePage } from "./views/ops/AssociatePerformance";
import { Calculators } from "./views/ops/Calculators";
import { MissingParcels } from "./views/ops/MissingParcels";
import { NextShift } from "./views/ops/NextShift";
import { PmShift } from "./views/ops/PmShift";
import { SortOverview } from "./views/ops/Sort";
import { StationResources, WorkItems } from "./views/ops/Station";
import { ProblemSolve, StowBuffers } from "./views/ops/Stow";
import { StationAgentExecution } from "./views/StationAgentExecution";

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Navigate to="/command" replace />} />
        <Route path="/command" element={<CommandCenter />} />
        <Route path="/agent" element={<AgentConsole />} />
        <Route path="/agent/investigations" element={<StationAgent />} />
        <Route path="/agent/executions/:id" element={<StationAgentExecution />} />
        <Route path="/induct" element={<SortOverview />} />
        <Route path="/stow" element={<StowBuffers />} />
        <Route path="/problem-solve" element={<ProblemSolve />} />
        <Route path="/inbound" element={<Inbound />} />
        <Route path="/inbound/trips/:tripId" element={<TripTracking />} />
        <Route path="/packages" element={<Packages />} />
        <Route path="/outbound" element={<OutboundOverview />} />
        <Route path="/pick" element={<Pick />} />
        <Route path="/stage" element={<Stage />} />
        <Route path="/dispatch" element={<Dispatch />} />
        <Route path="/high-value" element={<HighValue />} />
        <Route path="/closeout" element={<Closeout />} />
        <Route path="/pm-shift" element={<PmShift />} />
        <Route path="/missing-parcels" element={<MissingParcels />} />
        <Route path="/next-shift" element={<NextShift />} />
        <Route path="/associates" element={<Associates />} />
        <Route path="/associates/performance" element={<AssociatePerformancePage />} />
        <Route path="/labor" element={<Labor />} />
        <Route path="/calculators" element={<Calculators />} />
        <Route path="/station" element={<StationResources />} />
        <Route path="/work-items" element={<WorkItems />} />
        <Route path="/plan-vs-actual" element={<PlanVsActual />} />
        <Route path="/rotation" element={<Rotation />} />
        <Route path="/report" element={<ShiftReport />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/assistant" element={<Assistant />} />
        <Route path="/investigations" element={<AiInvestigations />} />
        <Route path="/investigations/:id" element={<AiInvestigationDetail />} />
        <Route path="/simulation" element={<DigitalTwinRunner />} />
        <Route path="/rl" element={<RlComparison />} />
        <Route path="/decisions" element={<DecisionHistory />} />
        <Route path="/decisions/:id" element={<DecisionDetail />} />
      </Routes>
    </Layout>
  );
}
