import { useState } from "react";
import { ApiKeysTab, UsersTab } from "./admin/AccessAdmin";
import { AuditTab, DataTab, IntegrationsTab } from "./admin/OperationsAdmin";
import { OrganizationTab, WorkflowTab } from "./admin/SettingsAdmin";
import { CustomFieldsTab, TaxonomyTab } from "./admin/TaxonomyAdmin";
import { GlossaryTab, IfsTab, RolesTab, WorkflowDefsTab } from "./admin/GovernanceAdmin";
import { Tabs, useAuth } from "../ui";

const ADMIN_TABS = ["Users", "Roles", "API keys", "Taxonomy", "Glossary", "Custom fields", "Workflow", "Workflows", "Integrations", "IFS", "Data", "Audit log", "Organization"] as const;
const HR_TABS = ["Users", "Taxonomy", "Glossary", "Data"] as const;

export default function Admin({ onBranding }: { onBranding: () => void }) {
  const { user } = useAuth();
  const tabs = (user.role === "admin" ? ADMIN_TABS : HR_TABS) as readonly string[];
  const [tab, setTab] = useState(tabs[0]);
  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">Administration</h1><p className="text-sm text-ink-muted">Roles: employee &lt; manager &lt; HR &lt; administrator. Every change is recorded in the audit log.</p></div>
      <div className="card"><Tabs tabs={tabs} active={tab} onChange={setTab} /></div>
      <div>
        {tab === "Users" && <UsersTab />}
        {tab === "API keys" && <ApiKeysTab />}
        {tab === "Taxonomy" && <TaxonomyTab />}
        {tab === "Custom fields" && <CustomFieldsTab />}
        {tab === "Workflow" && <WorkflowTab />}
        {tab === "Workflows" && <WorkflowDefsTab />}
        {tab === "Roles" && <RolesTab />}
        {tab === "IFS" && <IfsTab />}
        {tab === "Glossary" && <GlossaryTab />}
        {tab === "Integrations" && <IntegrationsTab />}
        {tab === "Data" && <DataTab />}
        {tab === "Audit log" && <AuditTab />}
        {tab === "Organization" && <OrganizationTab onBranding={onBranding} />}
      </div>
    </div>
  );
}
