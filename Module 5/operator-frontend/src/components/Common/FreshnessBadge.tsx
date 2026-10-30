import React from 'react';
import { Activity, AlertTriangle, Clock, HelpCircle } from 'lucide-react';
import { FreshnessLevel } from '../../types/operational_state';

interface FreshnessBadgeProps {
  level: FreshnessLevel;
  lastObservedAt?: string;
}

export const FreshnessBadge: React.FC<FreshnessBadgeProps> = ({ level, lastObservedAt }) => {
  const getBadgeConfig = () => {
    switch (level) {
      case 'FRESH':
        return {
          icon: <Activity size={14} className="icon-fresh" aria-hidden="true" />,
          label: 'FRESH',
          className: 'badge-fresh',
        };
      case 'DEGRADED':
        return {
          icon: <Clock size={14} className="icon-degraded" aria-hidden="true" />,
          label: 'DEGRADED',
          className: 'badge-degraded',
        };
      case 'STALE':
        return {
          icon: <AlertTriangle size={14} className="icon-stale" aria-hidden="true" />,
          label: 'STALE',
          className: 'badge-stale',
        };
      default:
        return {
          icon: <HelpCircle size={14} className="icon-unknown" aria-hidden="true" />,
          label: 'UNKNOWN',
          className: 'badge-unknown',
        };
    }
  };

  const config = getBadgeConfig();

  return (
    <span
      className={`freshness-badge ${config.className}`}
      title={lastObservedAt ? `Last observed: ${lastObservedAt}` : undefined}
      aria-label={`Freshness state: ${config.label}`}
    >
      {config.icon}
      <span className="badge-text">{config.label}</span>
    </span>
  );
};

