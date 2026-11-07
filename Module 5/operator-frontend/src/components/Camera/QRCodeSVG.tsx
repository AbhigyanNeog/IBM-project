import React, { useState, useEffect } from 'react';

interface QRCodeSVGProps {
  value: string;
  size?: number;
  fgColor?: string;
  bgColor?: string;
  className?: string;
}

export const QRCodeSVG: React.FC<QRCodeSVGProps> = ({
  value,
  size = 190,
  className = '',
}) => {
  const [svgContent, setSvgContent] = useState<string | null>(null);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    let isMounted = true;
    setLoadError(false);

    const fetchQr = async () => {
      try {
        const resp = await fetch(`/api/module1/qr?text=${encodeURIComponent(value)}`);
        if (!resp.ok) throw new Error('Failed to load QR code');
        const text = await resp.text();
        if (isMounted) {
          setSvgContent(text);
        }
      } catch {
        if (isMounted) {
          setLoadError(true);
        }
      }
    };

    if (value) {
      fetchQr();
    }

    return () => {
      isMounted = false;
    };
  }, [value]);

  if (loadError) {
    return (
      <div
        className={`qr-code-error-box ${className}`}
        style={{
          width: size,
          height: size,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          background: '#ffffff',
          color: '#1e293b',
          padding: 12,
          fontSize: 12,
          textAlign: 'center',
          borderRadius: 6,
        }}
      >
        <span style={{ fontWeight: 600, color: '#dc2626', marginBottom: 4 }}>QR Preview</span>
        <span style={{ fontSize: 11, color: '#64748b' }}>
          Please use the Direct URL below to pair your smartphone.
        </span>
      </div>
    );
  }

  if (!svgContent) {
    return (
      <div
        className={`qr-code-loading-box ${className}`}
        style={{
          width: size,
          height: size,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: '#ffffff',
          borderRadius: 6,
          color: '#64748b',
          fontSize: 11,
          fontFamily: 'monospace',
        }}
      >
        Generating QR...
      </div>
    );
  }

  return (
    <div
      className={`qr-code-svg-wrapper ${className}`}
      style={{
        width: size,
        height: size,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: '#ffffff',
        borderRadius: 6,
        padding: 4,
      }}
      dangerouslySetInnerHTML={{ __html: svgContent }}
    />
  );
};
