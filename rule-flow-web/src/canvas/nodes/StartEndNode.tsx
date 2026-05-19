import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';

interface StartEndData {
  variant: 'start' | 'end';
}

export const StartEndNode = memo(({ data }: NodeProps) => {
  const { variant } = data as unknown as StartEndData;
  const isStart = variant === 'start';

  return (
    <div className="relative flex items-center justify-center cursor-move" style={{ width: 32, height: 32 }}>
      {/* outer circle */}
      <div
        className="absolute inset-0 rounded-full border-2 pointer-events-none"
        style={{ borderColor: '#fff' }}
      />
      {/* icon */}
      <span className="relative z-10 text-sm leading-none pointer-events-none" style={{ color: '#fff' }}>
        {isStart ? '▶' : '■'}
      </span>

      {!isStart && (
        <Handle type="target" position={Position.Top} className="!w-2.5 !h-2.5 !border-2 !bg-black" style={{ borderColor: '#fff' }} />
      )}
      {isStart && (
        <Handle type="source" position={Position.Bottom} className="!w-2.5 !h-2.5 !border-2 !bg-black" style={{ borderColor: '#fff' }} />
      )}
    </div>
  );
});
