"use client";

import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { SparkleIcon } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useState } from "react";
import { appCopy } from "../../../content/app.pt-BR";
import { EmptyState, PageHeader } from "../../../ui";

export default function LogosPage() {
  const [projectFilter, setProjectFilter] = useState("all");

  return (
    <div style={{ display: "grid", gap: "1.5rem" }}>
      <PageHeader
        title={appCopy.logos.title}
        description={appCopy.logos.subtitle}
        actions={
          <TextField
            select
            size="small"
            label={appCopy.logos.filterLabel}
            value={projectFilter}
            onChange={(event) => setProjectFilter(event.target.value)}
            sx={{ minWidth: "12rem" }}
          >
            <MenuItem value="all">{appCopy.logos.allProjects}</MenuItem>
          </TextField>
        }
      />

      <EmptyState
        icon={<SparkleIcon size={26} weight="duotone" />}
        title={appCopy.logos.emptyTitle}
        description={appCopy.logos.emptyDescription}
        primaryAction={
          <Button component={Link} href="/app" variant="contained">
            {appCopy.logos.goHome}
          </Button>
        }
      />
    </div>
  );
}
