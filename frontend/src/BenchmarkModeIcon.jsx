import React from 'react';

const colors = {
  outline: '#172e40',
  blue: '#3c83cd',
  teal: '#35b5ab',
  gold: '#ffca65',
  paper: '#fff9ec',
  check: '#088e83',
};

function Agent({ x, y, scale = 1, color = colors.blue, smiling = false }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`} fill={color}>
      <path d="M0 6c-5.7 0-10.4 4.4-10.9 10.1a1.8 1.8 0 0 0 1.8 1.9H9.1a1.8 1.8 0 0 0 1.8-1.9C10.4 10.4 5.7 6 0 6Z" />
      <circle r="6.3" />
      {smiling && (
        <g stroke="none" fill={colors.outline}>
          <circle cx="-2" r=".65" />
          <circle cx="2" r=".65" />
          <path d="M-1.8 2a2.3 2.3 0 0 0 3.6 0" fill="none" stroke={colors.outline} strokeWidth=".9" />
        </g>
      )}
    </g>
  );
}

function SpeechBubbles() {
  const bubble = 'M17 8C9 8 3 13.5 3 20.5c0 4.1 2 7.4 5.1 9.7L5 37l8.1-4.2c1.2.3 2.6.5 3.9.5 8.1 0 14.5-5.6 14.5-12.8S25.1 8 17 8Z';

  return (
    <>
      <path d={bubble} fill={colors.blue} />
      <path d={bubble} transform="translate(48 0) scale(-1 1)" fill={colors.teal} />
    </>
  );
}

function Checkmark({ path, width = 2.6, border = false }) {
  return (
    <g fill="none">
      {border && <path d={path} stroke={colors.paper} strokeWidth={width + 2.5} />}
      <path d={path} stroke={colors.check} strokeWidth={width} />
    </g>
  );
}

function Gavel() {
  return (
    <g fill={colors.gold}>
      <rect x="14.5" y="33" width="12" height="4" rx="2" />
      <g transform="translate(24 21) rotate(-42)">
        <path d="M-2 3h4v12a2 2 0 0 1-4 0V3Z" />
        <rect x="-8.5" y="-4" width="17" height="8" rx="2" />
        <rect x="-9" y="-5" width="3.5" height="10" rx="1.2" />
        <rect x="5.5" y="-5" width="3.5" height="10" rx="1.2" />
      </g>
    </g>
  );
}

function AverageBars() {
  return (
    <>
      <rect x="7" y="27" width="8" height="12" rx="1.5" fill={colors.blue} />
      <rect x="20" y="11" width="8" height="28" rx="1.5" fill={colors.teal} />
      <rect x="33" y="24" width="8" height="15" rx="1.5" fill={colors.gold} />
      <path d="M4 39h40M5 21h38" strokeWidth="2.6" />
    </>
  );
}

function ModeArtwork({ kind }) {
  switch (kind) {
    case 'mmlu-single':
      return (
        <>
          <Agent x={16} y={16} scale={1.1} />
          <path d="M25 22h11l7 7v13H25z" fill={colors.paper} />
          <path d="M36 22v7h7" fill="none" />
          <Checkmark path="m29.5 35 3.2 3.2 5.9-6" />
        </>
      );
    case 'debate':
    case 'convergence':
      return (
        <>
          <SpeechBubbles />
          {kind === 'debate' ? <Gavel /> : <Checkmark path="m17 23 5 5 10.5-11" width={3.4} border />}
        </>
      );
    case 'collaborative-convergence':
      return (
        <>
          <path d="M16 6h16a7 7 0 0 1 0 14h-1l2 5-6-5h-6l-6 5 2-5h-1a7 7 0 0 1 0-14Z" fill={colors.gold} />
          <Agent x={13} y={28} scale={.84} smiling />
          <Agent x={35} y={28} scale={.84} color={colors.teal} smiling />
        </>
      );
    case 'voting':
      return (
        <>
          <Agent x={8.8} y={15} scale={.68} />
          <Agent x={24} y={12.5} scale={.68} color={colors.gold} />
          <Agent x={39.2} y={15} scale={.68} />
          <Agent x={16.4} y={30} scale={.68} color={colors.teal} />
          <Agent x={31.6} y={30} scale={.68} color={colors.teal} />
        </>
      );
    case 'forecast-single':
      return (
        <>
          <Agent x={14} y={17} scale={1.06} />
          <path d="M18 37a13.5 13.5 0 0 1 27 0Z" fill={colors.blue} stroke="none" />
          <path d="M18 37a13.5 13.5 0 0 1 4-9.5l9.5 9.5Z" fill={colors.teal} stroke="none" />
          <path d="m31.5 37 9.5-9.5A13.5 13.5 0 0 1 45 37Z" fill={colors.gold} stroke="none" />
          <path d="M24 37a7.5 7.5 0 0 1 15 0Z" fill={colors.paper} stroke="none" />
          <path d="M18 37a13.5 13.5 0 0 1 27 0ZM31.5 37l5.5-6" fill="none" />
          <circle cx="31.5" cy="37" r="1.5" fill={colors.outline} />
        </>
      );
    case 'average':
    case 'revision-average':
      return (
        <>
          <AverageBars />
          {kind === 'revision-average' && (
            <path d="m32 17 1.5-5L40 5.5a2.2 2.2 0 0 1 3 3l-6.5 6.5-4.5 2Zm6.5-10 3 3" fill={colors.gold} />
          )}
        </>
      );
    default:
      return null;
  }
}

export default function BenchmarkModeIcon({ kind, size = 36 }) {
  return (
    <svg
      className="benchmark-mode-icon"
      data-mode-icon={kind}
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      stroke={colors.outline}
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <ModeArtwork kind={kind} />
    </svg>
  );
}

export function BenchmarkModeLabel({ icon, children }) {
  if (!icon) return children;

  return (
    <span className="benchmark-mode-label">
      <BenchmarkModeIcon kind={icon} size={22} />
      <span>{children}</span>
    </span>
  );
}

export function BenchmarkModeSelect({ icon, children }) {
  return (
    <span className="benchmark-mode-select">
      {icon && <BenchmarkModeIcon kind={icon} size={22} />}
      {children}
    </span>
  );
}
