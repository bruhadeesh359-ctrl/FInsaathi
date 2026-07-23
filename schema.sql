-- FinSaathi Database Schema (PostgreSQL for Supabase)

-- 1. Users Table (Stores Authentication Data)
CREATE TABLE IF NOT EXISTS public.users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- 2. Profiles Table (Stores Financial Profile)
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    age INTEGER,
    income_monthly NUMERIC,
    risk_appetite TEXT,
    goals JSONB,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- 3. Portfolios Table (Stores Paper Trading & Real Holdings)
CREATE TABLE IF NOT EXISTS public.portfolios (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    average_price NUMERIC NOT NULL,
    asset_type TEXT DEFAULT 'stock',
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    UNIQUE(user_id, symbol)
);

-- Enable Row Level Security (RLS) for all tables
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.portfolios ENABLE ROW LEVEL SECURITY;

-- Note: We are using a FastAPI backend with a Service/Anon Key, so we will create a policy to allow the backend full access.
-- If users query directly from frontend, they need stricter policies.
CREATE POLICY "Enable read/write access for all users via API" ON public.users FOR ALL USING (true);
CREATE POLICY "Enable read/write access for all users via API" ON public.profiles FOR ALL USING (true);
CREATE POLICY "Enable read/write access for all users via API" ON public.portfolios FOR ALL USING (true);

-- Note: LangGraph's PostgresSaver will automatically create its own `checkpoints` and `checkpoint_blobs` tables when `setup()` is called in the backend.
