export const LANGUAGES = [
    { id: 'tamil', label: 'Tamil' },
    { id: 'thanglish', label: 'Thanglish' },
    { id: 'english', label: 'English' },
    { id: 'hindi', label: 'Hindi' },
    { id: 'malayalam', label: 'Malayalam' },
    { id: 'telugu', label: 'Telugu' },
    { id: 'kannada', label: 'Kannada' },
    { id: 'marathi', label: 'Marathi' },
] as const;

export const INDUSTRY_CHIPS = [
    { id: 'clinic', label: 'Clinic / Hospital', prompt: 'Create a 24/7 Tamil & English clinic receptionist that books appointments and handles urgent calls' },
    { id: 'real_estate', label: 'Real Estate', prompt: 'Create a property enquiry agent that qualifies buyers, shares project details and schedules site visits' },
    { id: 'restaurant', label: 'Restaurant', prompt: 'Create a restaurant assistant that takes table reservations and answers menu and timing questions' },
    { id: 'education', label: 'Education', prompt: 'Create an admissions agent that answers course questions and books counselling calls' },
    { id: 'retail', label: 'Retail / E-commerce', prompt: 'Create an order support agent that tracks orders, handles returns and recovers abandoned carts' },
    { id: 'home_services', label: 'Home Services', prompt: 'Create a booking agent for plumbing, electrical and repair visits with fast emergency routing' },
] as const;

export const EXAMPLE_PROMPTS = [
    'Create a 24/7 Tamil & English clinic receptionist that books appointments and handles urgent calls…',
    'Build a Hindi sales agent that calls new leads and books site visits…',
    'Make a Thanglish support agent that answers delivery and refund questions…',
];

export const STEPS = ['Describe', 'Questions', 'Confirm', 'Launch'] as const;
