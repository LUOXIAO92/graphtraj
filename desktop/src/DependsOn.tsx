import React from 'react';
import type { Task } from '../electron/types';
import { dependencyArtifact } from './monitor-graph';

/** The inspector's 'Depends on' value: each #id link, followed by the artifact it consumes when recorded. */
export function DependsOn({ task, select }: { task: Task; select: (id: string) => void }) {
  if (!task.dependencies.length) return <>No tasks</>;
  return <>{task.dependencies.map((id, index) => {
    const artifact = dependencyArtifact(task, id);
    return <React.Fragment key={id}>{index ? ', ' : ''}<button className="d-inspector-link" onClick={() => select(id)}>#{id}</button>{artifact && <span className="d-inspector-artifact"> ({artifact})</span>}</React.Fragment>;
  })}</>;
}
