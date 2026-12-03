import React, { useEffect, useState } from 'react';
import { AlertTriangle, Inbox, RefreshCw, VideoOff } from 'lucide-react';
import { api } from '../services/apiClient';

export const LoadingState: React.FC<{ label?: string }> = ({ label = 'Загрузка данных…' }) => (
  <div className="bento-card flex flex-col items-center justify-center py-16 px-6">
    <div className="w-8 h-8 border-2 border-graphite-700 border-t-gov rounded-full animate-spin mb-3.5" />
    <p className="text-sm font-medium text-slate-400">{label}</p>
  </div>
);

export const ApiErrorState: React.FC<{ message: string; onRetry?: () => void }> = ({
  message,
  onRetry,
}) => (
  <div className="bento-card flex flex-col items-center justify-center py-12 px-6 border-red-500/35 text-center">
    <div className="w-12 h-12 rounded-2xl bg-red-500/12 flex items-center justify-center mb-3.5">
      <AlertTriangle className="w-6 h-6 text-red-500" />
    </div>
    <h3 className="text-base font-semibold text-slate-100 mb-1">Не удалось выполнить запрос</h3>
    <p className="text-sm text-slate-400 max-w-lg mb-5">{message}</p>
    {onRetry && (
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gov hover:bg-gov-hover text-white text-sm font-semibold shadow-sm"
      >
        <RefreshCw className="w-4 h-4" />
        Повторить попытку
      </button>
    )}
  </div>
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ title, description, action }) => (
  <div className="bento-card flex flex-col items-center justify-center py-16 px-6 text-center">
    <div className="w-12 h-12 rounded-2xl bg-graphite-850 flex items-center justify-center mb-3.5">
      <Inbox className="w-6 h-6 text-slate-400" />
    </div>
    <h3 className="text-base font-semibold text-slate-100 mb-1">{title}</h3>
    <p className="text-sm text-slate-400 max-w-md mb-5 leading-relaxed">{description}</p>
    {action}
  </div>
);

export const StreamOfflineState: React.FC<{
  reason?: string | null;
  onAction?: () => void;
  actionLabel?: string;
}> = ({ reason, onAction, actionLabel }) => (
  <div className="video-stage w-full h-full min-h-[340px] flex flex-col items-center justify-center rounded-xl p-8 text-center">
    <div className="w-12 h-12 rounded-2xl bg-white/10 flex items-center justify-center mb-3.5">
      <VideoOff className="w-6 h-6 text-white/70" />
    </div>
    <p className="text-base font-semibold text-white mb-1.5">Видеопоток ожидает запуска</p>
    <p className="text-sm text-white/65 max-w-md mb-5">
      {reason || 'Источник видеосигнала остановлен или переподключается.'}
    </p>
    {onAction && actionLabel && (
      <button
        type="button"
        onClick={onAction}
        className="px-4 py-2.5 rounded-xl bg-gov hover:bg-gov-hover text-white text-sm font-semibold shadow-sm"
      >
        {actionLabel}
      </button>
    )}
  </div>
);

export const ProtectedEvidenceImage: React.FC<{
  imageUrl: string | null | undefined;
  alt: string;
  className?: string;
}> = ({
  imageUrl,
  alt,
  className = 'w-full h-64 object-cover rounded-xl border border-graphite-700 video-stage',
}) => {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let revokedUrl: string | null = null;
    let cancelled = false;
    setSrc(null);
    setError(null);

    if (!imageUrl) {
      setError('Доказательный кадр не сохранён');
      return;
    }

    api
      .fetchProtectedImageObjectUrl(imageUrl)
      .then((objUrl) => {
        if (cancelled) {
          if (objUrl.startsWith('blob:')) URL.revokeObjectURL(objUrl);
          return;
        }
        if (objUrl.startsWith('blob:')) revokedUrl = objUrl;
        setSrc(objUrl);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Ошибка загрузки кадра');
        }
      });

    return () => {
      cancelled = true;
      if (revokedUrl) URL.revokeObjectURL(revokedUrl);
    };
  }, [imageUrl]);

  if (error) {
    return (
      <div className="video-stage w-full h-64 flex flex-col items-center justify-center rounded-xl text-white/65 text-xs px-4 text-center">
        <VideoOff className="w-6 h-6 mb-2 text-white/45" />
        <span>{error}</span>
      </div>
    );
  }

  if (!src) {
    return (
      <div className="video-stage w-full h-64 flex items-center justify-center rounded-xl text-white/65 text-xs">
        Загрузка защищённого кадра…
      </div>
    );
  }

  return <img src={src} alt={alt} className={className} />;
};
