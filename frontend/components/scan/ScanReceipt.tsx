'use client';

import { useEffect, useRef, useState } from "react";
import { useRouter } from 'next/navigation';
import { ACCOUNT_DELETED_TEXT, SignOutSessionButton } from '@/app/AccountDeletedNotice';
import { api } from '@/lib/api';
import { rateLimitWait, useRetryCountdown } from '@/lib/rateLimit';
import { softDisabled } from '@/lib/softDisabled';
import { rateLimitUploadStatus } from '@/lib/rateLimitCopy';
import { RateLimitNotice } from '@/components/RateLimitNotice';
import { RateLimitButtonText } from '@/components/RateLimitButtonText';
import { Camera, Check, Clock, ImagePlus, Loader2, Upload, X } from 'lucide-react';
import { clsx } from 'clsx';

type UploadState = 'idle' | 'preview' | 'uploading' | 'success' | 'error';

export function ScanReceipt() {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const cameraInputRef = useRef<HTMLInputElement>(null);
  const uploadButtonRef = useRef<HTMLButtonElement>(null);

  const [state, setState] = useState<UploadState>('idle');
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const accountDeleted = useRef(false);
  const uploadWait = useRetryCountdown();

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  useEffect(() => {
    if (state === 'preview') uploadButtonRef.current?.focus();
  }, [state]);

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (accountDeleted.current) {
      e.target.value = '';
      setError(ACCOUNT_DELETED_TEXT);
      setState('error');
      return;
    }

    if (!file.type.startsWith('image/') && file.type !== 'application/pdf') {
      setError('Escolha uma imagem ou PDF.');
      setState('idle');
      return;
    }

    if (file.size > 10 * 1024 * 1024) {
      setError('O ficheiro tem de ter menos de 10 MB.');
      return;
    }

    setSelectedFile(file);
    setError(null);

    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }

    if (file.type.startsWith('image/')) {
      setPreviewUrl(URL.createObjectURL(file));
    } else {
      setPreviewUrl(null);
    }

    setState('preview');
  };

  const handleUpload = async () => {
    if (!selectedFile) return;

    try {
      setState('uploading');
      setError(null);
      await api.uploadFile(selectedFile);
      setState('success');
      setTimeout(() => {
        router.push('/receipts');
      }, 800);
    } catch (err) {
      console.error('Upload failed:', err);
      const wait = rateLimitWait(err);
      if (wait !== null) {
        uploadWait.start(wait, rateLimitUploadStatus(wait));
        setState('preview');
        return;
      }
      const message =
        typeof err === 'object' && err !== null && 'message' in err && typeof err.message === 'string'
          ? err.message
          : '';
      const status =
        typeof err === 'object' && err !== null && 'status' in err ? Number(err.status) : 0;
      if (status === 410) accountDeleted.current = true;
      setError(
        status === 410
          ? ACCOUNT_DELETED_TEXT
          : status === 415 && message
            ? message
            : 'O carregamento falhou. Tente outra vez.',
      );
      setState('error');
    }
  };

  const handleCancel = () => {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    setPreviewUrl(null);
    setSelectedFile(null);
    if (!accountDeleted.current) setError(null);
    // Its text says the file is still selected, so it no longer applies; the region stays and empties.
    uploadWait.clear();
    setState('idle');
    if (fileInputRef.current) fileInputRef.current.value = '';
    if (cameraInputRef.current) cameraInputRef.current.value = '';
  };

  return (
    <div className="p-4 md:px-0">
      <input
        ref={cameraInputRef}
        type="file"
        accept="image/*"
        capture="environment"
        onChange={handleFileSelect}
        className="hidden"
      />
      <input
        ref={fileInputRef}
        type="file"
        accept="image/*,application/pdf"
        onChange={handleFileSelect}
        className="hidden"
      />

      {/* One stack for both views, so the 429 status region below stays mounted across them (W3C ARIA22). */}
      <div className="space-y-4">
        {state === 'idle' ? (
          <>
            {error && (
              <div className="card p-3 bg-red-50 border-red-200" role="alert">
                <p id={error === ACCOUNT_DELETED_TEXT ? 'upload-deleted-message' : undefined} className="text-sm text-red-700">{error}</p>
                {error === ACCOUNT_DELETED_TEXT ? (
                  <SignOutSessionButton autoFocus describedBy="upload-deleted-message" />
                ) : null}
              </div>
            )}
            {/* On a short screen (phone in landscape) the tile is a row, so it and 'Carregar PDF ou foto' fit above the nav */}
            <button
              onClick={() => cameraInputRef.current?.click()}
              className="card p-8 w-full flex flex-col items-center justify-center gap-4 hover:bg-gray-50 transition-colors border-2 border-dashed border-gray-300 [@media(max-height:500px)]:flex-row [@media(max-height:500px)]:p-4"
            >
              <div className="w-20 h-20 rounded-full bg-primary-100 flex items-center justify-center [@media(max-height:500px)]:w-12 [@media(max-height:500px)]:h-12">
                <Camera className="w-10 h-10 text-primary-600" />
              </div>
              <div className="text-center">
                <p className="text-lg font-medium text-gray-900">Fotografar</p>
                <p className="text-sm text-gray-500">Use a câmara para um recibo</p>
              </div>
            </button>

            <button
              onClick={() => fileInputRef.current?.click()}
              className="card p-4 w-full flex items-center justify-center gap-3 hover:bg-gray-50 transition-colors"
            >
              <ImagePlus className="w-6 h-6 text-gray-500" />
              <span className="font-medium text-gray-700">Carregar PDF ou foto</span>
            </button>

            <p className="text-center text-sm text-gray-500">JPG, PNG, PDF · máximo 10 MB</p>
          </>
        ) : (
          <>
            <div className="card overflow-hidden">
              {previewUrl ? (
                <img
                  src={previewUrl}
                  alt="Pré-visualização"
                  className="w-full object-contain max-h-80 bg-gray-100"
                />
              ) : selectedFile ? (
                <div className="p-8 text-center bg-gray-100">
                  <Upload className="w-12 h-12 text-gray-400 mx-auto mb-2" />
                  <p className="text-gray-600">{selectedFile.name}</p>
                  <p className="text-sm text-gray-500">{(selectedFile.size / 1024).toFixed(1)} KB</p>
                </div>
              ) : null}
            </div>

            {error && (
              <div className="card p-3 bg-red-50 border-red-200" role="alert">
                <p id={error === ACCOUNT_DELETED_TEXT ? 'upload-deleted-message' : undefined} className="text-sm text-red-700">{error}</p>
                {error === ACCOUNT_DELETED_TEXT ? (
                  <SignOutSessionButton autoFocus describedBy="upload-deleted-message" />
                ) : null}
              </div>
            )}
          </>
        )}

        <RateLimitNotice message={uploadWait.message} />

        {state !== 'idle' && (
          <>
            {state === 'success' && (
              <div className="card p-4 bg-green-50 border-green-200 flex items-center gap-3">
                <Check className="w-6 h-6 text-green-600" />
                <div>
                  <p className="font-medium text-green-900">Carregado</p>
                  <p className="text-sm text-green-700">A extrair dados do documento…</p>
                </div>
              </div>
            )}

            {state === 'preview' && (
              <p id="upload-ready-hint" className="text-sm text-gray-600">
                O ficheiro está selecionado. Carregue em «Carregar» para o enviar.
              </p>
            )}

            {state !== 'success' && (
              <div className="flex gap-3">
                <button
                  onClick={handleCancel}
                  disabled={state === 'uploading'}
                  className="btn-secondary btn-lg flex-1 flex items-center justify-center gap-2"
                >
                  <X className="w-5 h-5" />
                  Cancelar
                </button>
                <button
                  ref={uploadButtonRef}
                  disabled={error === ACCOUNT_DELETED_TEXT}
                  {...softDisabled(state === 'uploading' || uploadWait.seconds !== null)}
                  onClick={handleUpload}
                  aria-describedby={state === 'preview' ? 'upload-ready-hint' : undefined}
                  className={clsx(
                    'btn-primary btn-lg flex-1 flex items-center justify-center gap-2',
                    state === 'uploading' && 'opacity-75'
                  )}
                >
                  {state === 'uploading' ? (
                    <>
                      <Loader2 className="w-5 h-5 animate-spin" />
                      A carregar…
                    </>
                  ) : uploadWait.seconds !== null ? (
                    <>
                      <Clock className="w-5 h-5" aria-hidden="true" />
                      <RateLimitButtonText seconds={uploadWait.seconds} />
                    </>
                  ) : (
                    <>
                      <Check className="w-5 h-5" />
                      Carregar
                    </>
                  )}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
