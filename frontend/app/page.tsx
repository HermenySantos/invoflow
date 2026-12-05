import { Suspense } from 'react';
import type { Metadata } from 'next';
import { LandingPage } from '@/components/landing/LandingPage';
import { landingCopy } from '@/components/landing/copy';
import { AccountDeletedNotice } from './AccountDeletedNotice';

const pt = landingCopy.pt;

export const metadata: Metadata = {
  title: pt.metaTitle,
  description: pt.metaDescription,
  alternates: { canonical: 'https://invoflow.pt/' },
  openGraph: {
    title: pt.ogTitle,
    description: pt.ogDescription,
    url: 'https://invoflow.pt/',
    images: ['https://invoflow.pt/assets/poster-review.jpg'],
  },
};

export default function Home() {
  return (
    <>
      <Suspense fallback={null}>
        <AccountDeletedNotice />
      </Suspense>
      <LandingPage />
    </>
  );
}
