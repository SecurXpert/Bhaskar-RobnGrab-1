
#app/services/currency_service.py

import os
import requests
import logging
from fastapi import HTTPException
from typing import Optional
from decimal import Decimal , ROUND_HALF_UP

# Configure logging
logger = logging.getLogger(__name__)

# Get API key from environment variable
API_KEY = os.getenv("CURRENCY_API_KEY", "")
API_BASE_URL = "https://api.currencyapi.com/v3/latest"
API_TIMEOUT = 5  # seconds

if not API_KEY:
    logger.warning("CURRENCY_API_KEY environment variable is not set. Currency conversion will fail.")


def convert_currency(amount_in_inr: float, target_currency: str) -> float:
    """
    Convert amount from INR to target currency using live API rates.
    
    Args:
        amount_in_inr (float): Amount in Indian Rupees to convert
        target_currency (str): Target currency code (e.g., 'USD', 'EUR')
    
    Returns:
        float: Converted amount rounded to 2 decimal places
    
    Raises:
        HTTPException: If validation fails or API call fails
    """
    
    # Validate inputs
    if amount_in_inr < 0:
        raise HTTPException(
            status_code=400,
            detail=f"Amount cannot be negative. Received: {amount_in_inr}"
        )
    
    if amount_in_inr == 0:
        return 0.0
    
    if not target_currency:
        raise HTTPException(
            status_code=400,
            detail="Target currency is required"
        )
    
    if target_currency not in SUPPORTED_CURRENCIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported currency: {target_currency}. Use /subscriptions/currencies endpoint for supported currencies."
        )
    
    if target_currency == "INR":
        return round(amount_in_inr, 2)
    
    if not API_KEY:
        raise HTTPException(
            status_code=500,
            detail="Currency conversion service is not configured. Please contact support."
        )
    
    try:
        url = f"{API_BASE_URL}?apikey={API_KEY}&base_currency=INR&currencies={target_currency}"
        
        response = requests.get(url, timeout=API_TIMEOUT)
        
        if response.status_code != 200:
            logger.error(f"Currency API error: Status {response.status_code}, Response: {response.text}")
            raise HTTPException(
                status_code=500,
                detail=f"Currency conversion API error: {response.status_code}"
            )
        
        data = response.json()
        
        # Validate API response structure
        if "data" not in data or target_currency not in data.get("data", {}):
            logger.error(f"Invalid API response structure: {data}")
            raise HTTPException(
                status_code=500,
                detail=f"Currency API returned invalid response for {target_currency}"
            )
        
        rate = data["data"][target_currency].get("value")
        
        if rate is None or not isinstance(rate, (int, float)):
            logger.error(f"Invalid exchange rate received for {target_currency}: {rate}")
            raise HTTPException(
                status_code=500,
                detail=f"Invalid exchange rate for {target_currency}"
            )
        
        if rate <= 0:
            logger.error(f"Exchange rate is invalid (non-positive): {rate} for {target_currency}")
            raise HTTPException(
                status_code=500,
                detail=f"Invalid exchange rate for {target_currency}"
            )
        
        # converted_amount = amount_in_inr * rate
        
        # return round(converted_amount, 2)
    
        converted_amount = Decimal(str(amount_in_inr)) * Decimal(str(rate))
        return float(
            converted_amount.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        
    except requests.exceptions.Timeout:
        logger.error(f"Currency API timeout while converting to {target_currency}")
        raise HTTPException(
            status_code=503,
            detail="Currency conversion service is temporarily unavailable (timeout)"
        )
    except requests.exceptions.RequestException as e:
        logger.error(f"Currency API request error: {str(e)}")
        raise HTTPException(
            status_code=503,
            detail="Currency conversion service is temporarily unavailable"
        )
    except Exception as e:
        logger.error(f"Unexpected error during currency conversion: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred during currency conversion"
        )


# ============================================================================
# SUPPORTED CURRENCIES DATABASE
# ============================================================================
# ISO 4217 Currency codes with metadata
# These currencies are supported for live conversion
# ============================================================================

SUPPORTED_CURRENCIES = {

    # INDIA
    "INR": {
        "name": "Indian Rupee",
        "country": "India"
    },

    # UNITED STATES
    "USD": {
        "name": "US Dollar",
        "country": "United States"
    },

    # EUROPEAN UNION
    "EUR": {
        "name": "Euro",
        "country": "European Union countries (Germany, France, Italy, Spain etc.)"
    },

    # UNITED KINGDOM
    "GBP": {
        "name": "British Pound Sterling",
        "country": "United Kingdom"
    },

    # UNITED ARAB EMIRATES
    "AED": {
        "name": "UAE Dirham",
        "country": "United Arab Emirates"
    },

    # JAPAN
    "JPY": {
        "name": "Japanese Yen",
        "country": "Japan"
    },

    # CHINA
    "CNY": {
        "name": "Chinese Yuan",
        "country": "China"
    },

    # CANADA
    "CAD": {
        "name": "Canadian Dollar",
        "country": "Canada"
    },

    # AUSTRALIA
    "AUD": {
        "name": "Australian Dollar",
        "country": "Australia"
    },

    # SINGAPORE
    "SGD": {
        "name": "Singapore Dollar",
        "country": "Singapore"
    },

    # SAUDI ARABIA
    "SAR": {
        "name": "Saudi Riyal",
        "country": "Saudi Arabia"
    },

    # QATAR
    "QAR": {
        "name": "Qatari Riyal",
        "country": "Qatar"
    },

    # SOUTH AFRICA
    "ZAR": {
        "name": "South African Rand",
        "country": "South Africa"
    },

    # TURKEY
    "TRY": {
        "name": "Turkish Lira",
        "country": "Turkey"
    },

    # RUSSIA
    "RUB": {
        "name": "Russian Ruble",
        "country": "Russia"
    },

    # BRAZIL
    "BRL": {
        "name": "Brazilian Real",
        "country": "Brazil"
    },

    # MEXICO
    "MXN": {
        "name": "Mexican Peso",
        "country": "Mexico"
    },

    # INDONESIA
    "IDR": {
        "name": "Indonesian Rupiah",
        "country": "Indonesia"
    },

    # MALAYSIA
    "MYR": {
        "name": "Malaysian Ringgit",
        "country": "Malaysia"
    },

    # THAILAND
    "THB": {
        "name": "Thai Baht",
        "country": "Thailand"
    },

    # PHILIPPINES
    "PHP": {
        "name": "Philippine Peso",
        "country": "Philippines"
    },

    # SOUTH KOREA
    "KRW": {
        "name": "South Korean Won",
        "country": "South Korea"
    },

    # SWITZERLAND
    "CHF": {
        "name": "Swiss Franc",
        "country": "Switzerland"
    },

    # NEW ZEALAND
    "NZD": {
        "name": "New Zealand Dollar",
        "country": "New Zealand"
    },

}


def get_supported_currencies() -> dict:
    """
    Get list of all supported currencies for conversion.
    
    Returns:
        dict: Dictionary mapping currency codes to their metadata
    """
    return SUPPORTED_CURRENCIES


def is_supported_currency(currency_code: str) -> bool:
    """
    Check if a currency code is supported.
    
    Args:
        currency_code (str): ISO 4217 currency code (e.g., 'USD', 'EUR')
    
    Returns:
        bool: True if currency is supported, False otherwise
    """
    return currency_code in SUPPORTED_CURRENCIES